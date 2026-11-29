"""The differential runner: execute one query under both engine models and diff the results.

Unlike ``detect.py`` (which flags that a query *might* trip a rule) and
``transpile.py`` (which rewrites syntax), this module actually runs the
query -- against a Hypothesis-generated table, under both the Athena and
BigQuery engine models from ``sql_parity_lab.engines.duckdb_engine`` -- and
reports which rows differ and which catalog rules could explain why. See
``docs/ENGINE_MODELS.md`` for exactly which rules the models approximate.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import zip_longest

import duckdb

from sql_parity_lab.engines.duckdb_engine import (
    MODEL_ATHENA,
    MODEL_BIGQUERY,
    ModelError,
    applicable_rule_ids,
    load_table,
    model_sql,
    query_has_order_by,
)
from sql_parity_lab.gen.schema import ColumnType, TableSpec
from sql_parity_lab.gen.strategies import generate_rows

_RID_COLUMN = "__rid"


@dataclass(frozen=True)
class RowDiff:
    """One row where the two models disagreed.

    ``row_index`` is the generated row's ``__rid`` (its 0-based insertion
    order) for a query with no ``ORDER BY`` of its own, since row identity
    is what's being compared. For a query that *does* have its own
    ``ORDER BY``, ``row_index`` is instead the 0-based position in the
    returned sequence, since result ordering is exactly what R004/R005
    test -- the two models can legitimately return the same rows carrying
    different ``__rid`` values at the same position.
    """

    row_index: int
    athena_row: tuple[object, ...] | None
    bigquery_row: tuple[object, ...] | None


@dataclass(frozen=True)
class DiffResult:
    sql: str
    athena_sql: str
    bigquery_sql: str
    columns: tuple[str, ...]
    row_count: int
    row_diffs: tuple[RowDiff, ...]
    applicable_rule_ids: tuple[str, ...]
    athena_error: str | None = None
    bigquery_error: str | None = None

    @property
    def diverges(self) -> bool:
        """True if the two models produced different results for this query.

        Only whether each model errored is compared, not the error message
        text: both models raising (even with a different message) means the
        two real engines are expected to agree that the query errors, which
        is not a parity trap.
        """
        if (self.athena_error is None) != (self.bigquery_error is None):
            return True
        if self.athena_error is not None:  # both errored
            return False
        return bool(self.row_diffs)


def run_diff(
    sql: str,
    table: TableSpec,
    *,
    n_rows: int = 20,
    seed: int = 0,
    source_engine: str = "athena",
) -> DiffResult:
    """Run ``sql`` against ``n_rows`` generated rows for ``table`` under both engine models.

    Raises :class:`sql_parity_lab.engines.duckdb_engine.ModelError` if
    ``sql`` doesn't parse as ``source_engine`` or isn't a single SELECT
    statement.
    """
    schema: dict[str, ColumnType] = {c.name: c.type for c in table.columns}
    rows = generate_rows(table, n_rows, seed=seed)

    rule_ids = applicable_rule_ids(sql, schema, source_engine=source_engine)
    athena_sql = model_sql(sql, schema, MODEL_ATHENA, source_engine=source_engine, prepend_columns=(_RID_COLUMN,))
    bigquery_sql = model_sql(sql, schema, MODEL_BIGQUERY, source_engine=source_engine, prepend_columns=(_RID_COLUMN,))

    con = duckdb.connect()
    con.execute("PRAGMA threads=1")
    load_table(con, table, rows)

    columns: tuple[str, ...] = ()
    athena_error: str | None = None
    bigquery_error: str | None = None
    athena_rows: list[tuple[object, ...]] = []
    bigquery_rows: list[tuple[object, ...]] = []

    try:
        cursor = con.execute(athena_sql)
        columns = tuple(d[0] for d in cursor.description)[1:]
        athena_rows = cursor.fetchall()
    except duckdb.Error as exc:
        athena_error = str(exc)

    try:
        cursor = con.execute(bigquery_sql)
        if not columns:
            columns = tuple(d[0] for d in cursor.description)[1:]
        bigquery_rows = cursor.fetchall()
    except duckdb.Error as exc:
        bigquery_error = str(exc)

    row_diffs: list[RowDiff] = []
    if athena_error is None and bigquery_error is None:
        if query_has_order_by(sql, source_engine=source_engine):
            # Result position is itself what R004/R005 test, so compare the
            # two sequences positionally rather than realigning by __rid.
            # The leading __rid column is still present in each raw row (it
            # rides along via prepend_columns) and must be stripped before
            # comparing/reporting, same as the non-ORDER BY path below.
            for position, (athena_row, bigquery_row) in enumerate(zip_longest(athena_rows, bigquery_rows)):
                stripped_athena = athena_row[1:] if athena_row is not None else None
                stripped_bigquery = bigquery_row[1:] if bigquery_row is not None else None
                if stripped_athena != stripped_bigquery:
                    row_diffs.append(
                        RowDiff(row_index=position, athena_row=stripped_athena, bigquery_row=stripped_bigquery)
                    )
        else:
            athena_by_rid = {row[0]: row[1:] for row in athena_rows}
            bigquery_by_rid = {row[0]: row[1:] for row in bigquery_rows}
            for rid in sorted(set(athena_by_rid) | set(bigquery_by_rid)):
                athena_row = athena_by_rid.get(rid)
                bigquery_row = bigquery_by_rid.get(rid)
                if athena_row != bigquery_row:
                    row_diffs.append(RowDiff(row_index=rid, athena_row=athena_row, bigquery_row=bigquery_row))

    return DiffResult(
        sql=sql,
        athena_sql=athena_sql,
        bigquery_sql=bigquery_sql,
        columns=columns,
        row_count=len(rows),
        row_diffs=tuple(row_diffs),
        applicable_rule_ids=rule_ids,
        athena_error=athena_error,
        bigquery_error=bigquery_error,
    )


__all__ = ["DiffResult", "RowDiff", "run_diff", "ModelError"]
