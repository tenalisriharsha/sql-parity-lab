"""Bytes-scanned estimation for a query against a table's statistics.

Both Athena and BigQuery store data in columnar formats, so a query only
pays for the columns it actually touches (anywhere -- SELECT list, WHERE,
GROUP BY, JOIN condition, ORDER BY), not the whole row. Both also support
partition pruning: a predicate that pins a partition column to a single
value lets the engine skip every partition that can't match, without
reading their data at all.

This module models exactly those two effects -- column pruning and a
narrow, documented form of partition pruning -- against the
:class:`sql_parity_lab.gen.schema.TableSpec`/``ColumnSpec`` shapes already
used by the row generator and the diff engine models, rather than inventing
a second table-schema representation. It does not run any query; it is a
static estimate from declared table statistics, the same way a real query
planner's own cost estimate is computed before execution.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from sql_parity_lab.cost.pricing import athena_cost_usd, bigquery_cost_usd
from sql_parity_lab.dialects import resolve_dialect
from sql_parity_lab.gen.schema import ColumnType, TableSpec

DEFAULT_AVG_BYTES: dict[ColumnType, int] = {
    ColumnType.INT: 8,  # fixed-width INT64/BIGINT physical column width (Parquet/ORC)
    ColumnType.FLOAT: 8,  # fixed-width DOUBLE physical column width
    ColumnType.TIMESTAMP: 8,  # fixed-width INT64 micro/millisecond encoding
    ColumnType.STRING: 16,  # placeholder average string length -- override with real stats via `avg_bytes`
    ColumnType.ARRAY_INT: 32,  # placeholder: ~4 INT64 elements -- override with real stats via `avg_bytes`
}
"""Average on-disk bytes per value, per column type, used when a caller
doesn't supply its own ``avg_bytes`` override. The fixed-width numeric types
reflect how Parquet/ORC actually store them; STRING and ARRAY_INT have no
single right answer without real table statistics, so their defaults are
documented placeholders, not measurements."""


@dataclass(frozen=True)
class ColumnStats:
    """Average on-disk bytes for one column, keyed by name to pair with a ``TableSpec`` column."""

    name: str
    avg_bytes: int


@dataclass(frozen=True)
class TableStats:
    """Everything the estimator needs about one table: its schema, size, and partitioning."""

    table: TableSpec
    row_count: int
    column_stats: tuple[ColumnStats, ...]
    partition_column: str | None = None
    partition_count: int = 1

    def avg_bytes_by_column(self) -> dict[str, int]:
        return {c.name: c.avg_bytes for c in self.column_stats}


def build_table_stats(
    table: TableSpec,
    row_count: int,
    *,
    avg_bytes: dict[str, int] | None = None,
    partition_column: str | None = None,
    partition_count: int = 1,
) -> TableStats:
    """Build :class:`TableStats` for ``table``, filling in ``DEFAULT_AVG_BYTES`` for any column not in ``avg_bytes``.

    Raises :class:`ValueError` if ``avg_bytes`` names a column not in
    ``table``, if ``partition_column`` isn't one of ``table``'s columns, or
    if ``partition_count`` is less than 1.
    """
    avg_bytes = avg_bytes or {}
    valid_names = set(table.column_names())
    unknown = set(avg_bytes) - valid_names
    if unknown:
        raise ValueError(f"avg_bytes names column(s) not in the table schema: {sorted(unknown)}")
    if partition_column is not None and partition_column not in valid_names:
        raise ValueError(f"partition_column {partition_column!r} is not in the table schema.")
    if partition_count < 1:
        raise ValueError(f"partition_count must be >= 1, got {partition_count}.")

    column_stats = tuple(
        ColumnStats(name=c.name, avg_bytes=avg_bytes.get(c.name, DEFAULT_AVG_BYTES[c.type])) for c in table.columns
    )
    return TableStats(
        table=table,
        row_count=row_count,
        column_stats=column_stats,
        partition_column=partition_column,
        partition_count=partition_count,
    )


@dataclass(frozen=True)
class CostEstimate:
    """One query's estimated bytes scanned and dollar cost on each engine."""

    sql: str
    referenced_columns: tuple[str, ...]
    partition_pruned: bool
    bytes_scanned: int
    athena_usd: float
    bigquery_usd: float


def _select_node(tree: exp.Expression) -> exp.Select | None:
    if isinstance(tree, exp.Select):
        return tree
    return tree.find(exp.Select)


def _has_star_projection(select: exp.Select) -> bool:
    for projection in select.expressions:
        if isinstance(projection, exp.Star):
            return True
        if isinstance(projection, exp.Column) and projection.name == "*":
            return True
    return False


def _referenced_columns(select: exp.Select, table: TableSpec) -> frozenset[str]:
    """Every table column the query touches anywhere (SELECT/WHERE/GROUP BY/JOIN/ORDER BY).

    Returns every column in ``table`` for a bare ``SELECT *``/``t.*`` (or if
    the query can't be analyzed as a single SELECT, handled by the caller),
    since the whole row is read in that case.
    """
    valid_names = set(table.column_names())
    if _has_star_projection(select):
        return frozenset(valid_names)
    return frozenset(c.name for c in select.find_all(exp.Column) if c.name in valid_names)


def _partition_pruned(select: exp.Select, partition_column: str | None) -> bool:
    """True if the query has a top-level (not OR-guarded) equality predicate on ``partition_column``.

    This only recognizes ``partition_column = <literal>`` (optionally
    combined with other predicates via AND); a range predicate, an OR
    branch, or an equality buried inside a function call is conservatively
    treated as "not pruned" -- a real engine may do better, but this
    estimator only models the one case it can state with confidence.
    """
    if partition_column is None:
        return False
    where = select.args.get("where")
    if where is None:
        return False
    for eq in where.find_all(exp.EQ):
        left, right = eq.left, eq.right
        is_match = (isinstance(left, exp.Column) and left.name == partition_column and isinstance(right, exp.Literal)) or (
            isinstance(right, exp.Column) and right.name == partition_column and isinstance(left, exp.Literal)
        )
        if not is_match:
            continue
        ancestor = eq.parent
        under_or = False
        while ancestor is not None:
            if isinstance(ancestor, exp.Or):
                under_or = True
                break
            ancestor = ancestor.parent
        if not under_or:
            return True
    return False


def estimate_cost(sql: str, stats: TableStats, *, source_engine: str = "athena") -> CostEstimate:
    """Estimate bytes scanned and dollar cost for ``sql`` against ``stats`` on each engine.

    Column pruning: only columns actually referenced in the query are
    billed. The partition column itself, if any, is never billed -- a
    Hive/Glue-style partition column lives in the file path, not in the
    file's own bytes, and BigQuery's partitioning column is pruned by
    metadata the same way, so filtering on it costs nothing either way.

    Partition pruning: see :func:`_partition_pruned` for exactly what's
    recognized. When it applies, the estimate scales by
    ``1 / stats.partition_count``, modeling an even split of data across
    partitions -- a simplification documented here, not a measurement.

    Raises :class:`ValueError` if ``sql`` doesn't parse as ``source_engine``.
    """
    try:
        tree = sqlglot.parse_one(sql, read=resolve_dialect(source_engine))
    except Exception as exc:  # sqlglot raises its own ParseError subclasses
        raise ValueError(f"Could not parse SQL as {source_engine}: {exc}") from exc

    select = _select_node(tree)
    avg_bytes_by_column = stats.avg_bytes_by_column()

    if select is None:
        referenced = frozenset(stats.table.column_names())
        pruned = False
    else:
        referenced = _referenced_columns(select, stats.table)
        pruned = _partition_pruned(select, stats.partition_column)

    billed_columns = referenced - ({stats.partition_column} if stats.partition_column else set())
    per_row_bytes = sum(avg_bytes_by_column[name] for name in billed_columns)
    bytes_scanned = per_row_bytes * stats.row_count
    if pruned:
        bytes_scanned //= stats.partition_count

    return CostEstimate(
        sql=sql,
        referenced_columns=tuple(sorted(referenced)),
        partition_pruned=pruned,
        bytes_scanned=bytes_scanned,
        athena_usd=athena_cost_usd(bytes_scanned),
        bigquery_usd=bigquery_cost_usd(bytes_scanned),
    )


__all__ = [
    "DEFAULT_AVG_BYTES",
    "ColumnStats",
    "CostEstimate",
    "TableStats",
    "build_table_stats",
    "estimate_cost",
]
