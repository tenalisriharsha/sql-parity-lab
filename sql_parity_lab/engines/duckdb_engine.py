"""DuckDB-backed Athena/BigQuery engine models.

See ``docs/ENGINE_MODELS.md`` for the design: which rules this module can
approximate, how, and which rules it deliberately leaves alone. In short,
this module rewrites a parsed query's AST to approximate each engine's
runtime behavior for exactly the five "same text, different result" rules
in the catalog (R001-R005), then renders the rewritten tree with
sqlglot's ``duckdb`` dialect so it can actually be executed.

This module only builds SQL strings and loads tables; it does not compare
results -- that is ``sql_parity_lab.diff``.
"""

from __future__ import annotations

import duckdb
import sqlglot
from sqlglot import exp

from sql_parity_lab.dialects import resolve_dialect
from sql_parity_lab.gen.schema import ColumnType, TableSpec

MODEL_ATHENA = "athena"
MODEL_BIGQUERY = "bigquery"
MODELS = (MODEL_ATHENA, MODEL_BIGQUERY)

DUCKDB_TYPE_MAP: dict[ColumnType, str] = {
    ColumnType.INT: "BIGINT",
    ColumnType.FLOAT: "DOUBLE",
    ColumnType.STRING: "VARCHAR",
    ColumnType.TIMESTAMP: "TIMESTAMP",
    ColumnType.ARRAY_INT: "BIGINT[]",
}

_INT_CAST_TYPES = frozenset(
    {exp.DataType.Type.INT, exp.DataType.Type.BIGINT, exp.DataType.Type.SMALLINT, exp.DataType.Type.TINYINT}
)

# No explicit NULLS clause -> this engine's default, keyed by (engine, is_desc).
_NULLS_FIRST_DEFAULT: dict[tuple[str, bool], bool] = {
    (MODEL_ATHENA, False): False,  # ORDER BY x [ASC] -> NULLS LAST
    (MODEL_ATHENA, True): True,  # ORDER BY x DESC -> NULLS FIRST
    (MODEL_BIGQUERY, False): True,  # ORDER BY x [ASC] -> NULLS FIRST
    (MODEL_BIGQUERY, True): False,  # ORDER BY x DESC -> NULLS LAST
}

_RID_COLUMN = "__rid"


class ModelError(ValueError):
    """Raised for an unknown model name or a query shape this module can't handle."""


def load_table(con: duckdb.DuckDBPyConnection, table: TableSpec, rows: list[dict[str, object]]) -> None:
    """Create ``table`` in ``con`` and load ``rows`` into it.

    Every table gets an internal ``__rid`` BIGINT column holding each row's
    0-based insertion index, in addition to ``table``'s own columns.
    ``sql_parity_lab.diff`` uses it to align the two models' result rows;
    a query against this table should avoid selecting ``__rid`` itself
    unless it means to.
    """
    columns_sql = ", ".join(f'"{c.name}" {DUCKDB_TYPE_MAP[c.type]}' for c in table.columns)
    con.execute(f'CREATE TABLE "{table.name}" ({_RID_COLUMN} BIGINT, {columns_sql})')
    if not rows:
        return
    names = table.column_names()
    placeholders = ", ".join("?" for _ in names)
    con.executemany(
        f'INSERT INTO "{table.name}" VALUES (?, {placeholders})',
        [[i, *(row[name] for name in names)] for i, row in enumerate(rows)],
    )


def _unwrap(node: exp.Expression) -> exp.Expression:
    while isinstance(node, exp.Paren):
        node = node.this
    return node


def _operand_type(node: exp.Expression, schema: dict[str, ColumnType]) -> ColumnType | None:
    """Statically determine a scalar expression's lab column type, if possible."""
    node = _unwrap(node)
    if isinstance(node, exp.Column):
        return schema.get(node.name)
    if isinstance(node, exp.Literal) and not node.is_string:
        return ColumnType.FLOAT if "." in node.this else ColumnType.INT
    if isinstance(node, exp.Cast):
        if node.to.this in _INT_CAST_TYPES:
            return ColumnType.INT
        if node.to.this in (exp.DataType.Type.DOUBLE, exp.DataType.Type.FLOAT):
            return ColumnType.FLOAT
    return None


def _numeric_operand_type(node: exp.Expression, schema: dict[str, ColumnType]) -> ColumnType | None:
    t = _operand_type(node, schema)
    return t if t in (ColumnType.INT, ColumnType.FLOAT) else None


def _rewrite_division(tree: exp.Expression, schema: dict[str, ColumnType], model: str) -> None:
    for div in list(tree.find_all(exp.Div)):
        left_type = _numeric_operand_type(div.this, schema)
        right_type = _numeric_operand_type(div.expression, schema)
        if left_type is None or right_type is None:
            continue  # operand type not statically known; leave native (same on both models)

        both_int = left_type is ColumnType.INT and right_type is ColumnType.INT
        left_sql = _unwrap(div.this).sql(dialect="duckdb")
        right_sql = _unwrap(div.expression).sql(dialect="duckdb")

        if model == MODEL_ATHENA:
            if not both_int:
                continue  # float division by zero is native IEEE-754 Infinity on Athena -- DuckDB already matches
            replacement_sql = (
                f"CASE WHEN ({right_sql}) = 0 THEN error('athena: division by zero') "
                f"ELSE CAST(TRUNC(CAST({left_sql} AS DOUBLE) / CAST({right_sql} AS DOUBLE)) AS BIGINT) END"
            )
        else:
            # BigQuery errors on division by zero for any numeric type, int or float.
            replacement_sql = (
                f"CASE WHEN ({right_sql}) = 0 THEN error('bigquery: division by zero') "
                f"ELSE CAST({left_sql} AS DOUBLE) / CAST({right_sql} AS DOUBLE) END"
            )
        div.replace(sqlglot.parse_one(replacement_sql, read="duckdb"))


def _rewrite_cast_rounding(tree: exp.Expression, schema: dict[str, ColumnType], model: str) -> None:
    for cast in list(tree.find_all(exp.Cast)):
        if cast.to.this not in _INT_CAST_TYPES:
            continue
        if _operand_type(cast.this, schema) is not ColumnType.FLOAT:
            continue
        inner_sql = cast.this.sql(dialect="duckdb")
        if model == MODEL_ATHENA:
            replacement_sql = f"CAST(TRUNC(CAST({inner_sql} AS DOUBLE)) AS BIGINT)"
        else:
            # DuckDB's native CAST rounds a float *column* half-to-even at
            # runtime (constant-folded literals round half-away-from-zero
            # instead, which is why a shell check against a literal looked
            # like a match -- it wasn't testing the code path real queries
            # take). round() does round-half-away-from-zero on columns too,
            # matching BigQuery's documented CAST rule.
            replacement_sql = f"CAST(round(CAST({inner_sql} AS DOUBLE)) AS BIGINT)"
        cast.replace(sqlglot.parse_one(replacement_sql, read="duckdb"))


def _force_null_ordering(tree: exp.Expression, model: str) -> None:
    for ordered in tree.find_all(exp.Ordered):
        is_desc = bool(ordered.args.get("desc"))
        ordered.set("nulls_first", _NULLS_FIRST_DEFAULT[(model, is_desc)])


def model_sql(
    sql: str,
    schema: dict[str, ColumnType],
    model: str,
    *,
    source_engine: str = "athena",
    prepend_columns: tuple[str, ...] = (),
) -> str:
    """Rewrite ``sql`` to approximate ``model``'s runtime behavior, as DuckDB SQL.

    ``schema`` maps column name to :class:`ColumnType` so the division and
    CAST rewrites can tell which operands are statically known to be the
    lab's ``int``/``float`` types; an operand that can't be resolved this
    way is left as DuckDB's native (float) behavior on both models.
    ``prepend_columns`` inserts extra leading SELECT expressions (raw
    column names) ahead of the query's own projection, used by
    ``sql_parity_lab.diff`` to carry the ``__rid`` alignment column through.
    Raises :class:`ModelError` for an unknown ``model`` name or if ``sql``
    doesn't parse as a single SELECT statement.
    """
    if model not in MODELS:
        raise ModelError(f"Unknown model {model!r}. Valid models: {', '.join(MODELS)}")

    dialect = resolve_dialect(source_engine)
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except Exception as exc:  # sqlglot raises ParseError/TokenError, both subclasses of Exception
        raise ModelError(f"Could not parse as {source_engine}: {exc}") from exc
    if not isinstance(tree, exp.Select):
        raise ModelError("Only a single SELECT statement is supported by the engine models.")

    _force_null_ordering(tree, model)
    _rewrite_division(tree, schema, model)
    _rewrite_cast_rounding(tree, schema, model)

    for column_name in reversed(prepend_columns):
        tree.expressions.insert(0, exp.column(column_name))

    return tree.sql(dialect="duckdb")


def applicable_rule_ids(sql: str, schema: dict[str, ColumnType], *, source_engine: str = "athena") -> tuple[str, ...]:
    """Return the catalog rule ids (sorted) that this query's shape could trigger.

    Structural, not model-specific: a query with an int/int division is
    tagged with both R001 and R002 regardless of which model later
    divides by a zero generated at runtime; see ``docs/ENGINE_MODELS.md``.
    """
    dialect = resolve_dialect(source_engine)
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except Exception as exc:
        raise ModelError(f"Could not parse as {source_engine}: {exc}") from exc

    rule_ids: set[str] = set()
    for div in tree.find_all(exp.Div):
        left_type = _numeric_operand_type(div.this, schema)
        right_type = _numeric_operand_type(div.expression, schema)
        if left_type is None or right_type is None:
            continue
        if left_type is ColumnType.INT and right_type is ColumnType.INT:
            rule_ids.add("R001")
        rule_ids.add("R002")
    for cast in tree.find_all(exp.Cast):
        if cast.to.this in _INT_CAST_TYPES and _operand_type(cast.this, schema) is ColumnType.FLOAT:
            rule_ids.add("R003")
    for ordered in tree.find_all(exp.Ordered):
        rule_ids.add("R005" if ordered.args.get("desc") else "R004")
    return tuple(sorted(rule_ids))


def query_has_order_by(sql: str, *, source_engine: str = "athena") -> bool:
    """True if ``sql`` has its own top-level ``ORDER BY``.

    ``sql_parity_lab.diff`` uses this to decide how to align the two
    models' result rows: an ordered query's row *position* is itself the
    thing R004/R005 test, so those rows must be compared positionally
    rather than realigned by the generated ``__rid`` column.
    """
    dialect = resolve_dialect(source_engine)
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except Exception as exc:
        raise ModelError(f"Could not parse as {source_engine}: {exc}") from exc
    return tree.args.get("order") is not None
