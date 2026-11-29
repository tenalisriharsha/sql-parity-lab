"""Tests for sql_parity_lab.engines.duckdb_engine: the DuckDB Athena/BigQuery
engine models.

These run real DuckDB and real sqlglot (nothing in sql_parity_lab is
mocked) since the whole point is that the rewritten SQL actually executes
and actually approximates each engine the way docs/ENGINE_MODELS.md
describes.
"""

from __future__ import annotations

import duckdb
import pytest

from sql_parity_lab.engines.duckdb_engine import (
    MODEL_ATHENA,
    MODEL_BIGQUERY,
    ModelError,
    applicable_rule_ids,
    load_table,
    model_sql,
    query_has_order_by,
)
from sql_parity_lab.gen.schema import ColumnSpec, ColumnType, TableSpec


def _connect_with(table: TableSpec, rows: list[dict[str, object]]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("PRAGMA threads=1")
    load_table(con, table, rows)
    return con


# --- load_table -------------------------------------------------------


def test_load_table_creates_rid_column_and_table_columns():
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT),))
    con = _connect_with(table, [{"a": 1}, {"a": 2}])
    result = con.execute('SELECT __rid, a FROM "t" ORDER BY __rid').fetchall()
    assert result == [(0, 1), (1, 2)]


def test_load_table_handles_empty_row_list():
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT),))
    con = _connect_with(table, [])
    assert con.execute('SELECT * FROM "t"').fetchall() == []


def test_load_table_loads_every_declared_column_type():
    import datetime as dt

    table = TableSpec(
        name="t",
        columns=(
            ColumnSpec("i", ColumnType.INT),
            ColumnSpec("f", ColumnType.FLOAT),
            ColumnSpec("s", ColumnType.STRING),
            ColumnSpec("ts", ColumnType.TIMESTAMP),
            ColumnSpec("arr", ColumnType.ARRAY_INT),
        ),
    )
    row = {"i": 5, "f": 1.5, "s": "hi", "ts": dt.datetime(2020, 1, 1), "arr": [1, 2, 3]}
    con = _connect_with(table, [row])
    result = con.execute('SELECT i, f, s, ts, arr FROM "t"').fetchone()
    assert result[0] == 5
    assert result[1] == 1.5
    assert result[2] == "hi"
    assert result[4] == [1, 2, 3]


def test_load_table_handles_null_values():
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT),))
    con = _connect_with(table, [{"a": None}])
    assert con.execute('SELECT a FROM "t"').fetchone() == (None,)


def test_load_table_handles_strings_with_quotes_safely():
    table = TableSpec(name="t", columns=(ColumnSpec("s", ColumnType.STRING),))
    tricky = "o'brien\"; DROP TABLE t; --"
    con = _connect_with(table, [{"s": tricky}])
    assert con.execute('SELECT s FROM "t"').fetchone() == (tricky,)
    # table must still exist: no injection via unparameterized SQL text.
    assert con.execute('SELECT count(*) FROM "t"').fetchone() == (1,)


# --- model_sql: R001/R002 integer division -----------------------------


def test_model_sql_int_division_truncates_on_athena():
    schema = {"a": ColumnType.INT, "b": ColumnType.INT}
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT), ColumnSpec("b", ColumnType.INT)))
    con = _connect_with(table, [{"a": 7, "b": 2}])
    sql = model_sql("SELECT a / b FROM t", schema, MODEL_ATHENA)
    assert con.execute(sql).fetchone() == (3,)


def test_model_sql_int_division_is_float_on_bigquery():
    schema = {"a": ColumnType.INT, "b": ColumnType.INT}
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT), ColumnSpec("b", ColumnType.INT)))
    con = _connect_with(table, [{"a": 7, "b": 2}])
    sql = model_sql("SELECT a / b FROM t", schema, MODEL_BIGQUERY)
    assert con.execute(sql).fetchone() == (3.5,)


def test_model_sql_int_division_by_zero_errors_on_both_models():
    schema = {"a": ColumnType.INT, "b": ColumnType.INT}
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT), ColumnSpec("b", ColumnType.INT)))
    con = _connect_with(table, [{"a": 7, "b": 0}])
    athena_sql = model_sql("SELECT a / b FROM t", schema, MODEL_ATHENA)
    bigquery_sql = model_sql("SELECT a / b FROM t", schema, MODEL_BIGQUERY)
    with pytest.raises(duckdb.Error):
        con.execute(athena_sql).fetchall()
    with pytest.raises(duckdb.Error):
        con.execute(bigquery_sql).fetchall()


def test_model_sql_float_division_by_zero_is_infinity_on_athena_but_errors_on_bigquery():
    schema = {"a": ColumnType.INT, "y": ColumnType.FLOAT}
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT), ColumnSpec("y", ColumnType.FLOAT)))
    con = _connect_with(table, [{"a": 7, "y": 0.0}])
    athena_sql = model_sql("SELECT a / y FROM t", schema, MODEL_ATHENA)
    bigquery_sql = model_sql("SELECT a / y FROM t", schema, MODEL_BIGQUERY)
    assert con.execute(athena_sql).fetchone() == (float("inf"),)
    with pytest.raises(duckdb.Error):
        con.execute(bigquery_sql).fetchall()


def test_model_sql_division_with_unresolvable_operand_is_left_native_on_both_models():
    schema = {"a": ColumnType.INT, "s": ColumnType.STRING}
    sql = "SELECT a / LENGTH(s) FROM t"
    athena_sql = model_sql(sql, schema, MODEL_ATHENA)
    bigquery_sql = model_sql(sql, schema, MODEL_BIGQUERY)
    assert athena_sql == bigquery_sql == "SELECT a / LENGTH(s) FROM t"


# --- model_sql: R003 CAST rounding -------------------------------------


def test_model_sql_cast_float_to_int_truncates_on_athena():
    schema = {"x": ColumnType.FLOAT}
    table = TableSpec(name="t", columns=(ColumnSpec("x", ColumnType.FLOAT),))
    con = _connect_with(table, [{"x": 2.5}])
    sql = model_sql("SELECT CAST(x AS INT) FROM t", schema, MODEL_ATHENA)
    assert con.execute(sql).fetchone() == (2,)


def test_model_sql_cast_float_to_int_rounds_half_away_from_zero_on_bigquery():
    schema = {"x": ColumnType.FLOAT}
    table = TableSpec(name="t", columns=(ColumnSpec("x", ColumnType.FLOAT),))
    con = _connect_with(table, [{"x": 2.5}])
    sql = model_sql("SELECT CAST(x AS INT) FROM t", schema, MODEL_BIGQUERY)
    assert con.execute(sql).fetchone() == (3,)


def test_model_sql_cast_float_to_int_rounds_negative_half_away_from_zero_on_bigquery():
    # docs/ENGINE_MODELS.md calls out -2.5 specifically: round-half-away-from-zero
    # must round it to -3, not -2 (which is what round-half-to-even would give).
    schema = {"x": ColumnType.FLOAT}
    table = TableSpec(name="t", columns=(ColumnSpec("x", ColumnType.FLOAT),))
    con = _connect_with(table, [{"x": -2.5}])
    sql = model_sql("SELECT CAST(x AS INT) FROM t", schema, MODEL_BIGQUERY)
    assert con.execute(sql).fetchone() == (-3,)


def test_model_sql_cast_float_to_int_rounds_half_to_even_boundary_on_bigquery():
    # 0.5 is the other boundary docs/ENGINE_MODELS.md implies is risky: DuckDB's
    # native vectorized CAST would round-half-to-even here (0.5 -> 0), but
    # BigQuery's documented rule is round-half-away-from-zero (0.5 -> 1).
    schema = {"x": ColumnType.FLOAT}
    table = TableSpec(name="t", columns=(ColumnSpec("x", ColumnType.FLOAT),))
    con = _connect_with(table, [{"x": 0.5}])
    sql = model_sql("SELECT CAST(x AS INT) FROM t", schema, MODEL_BIGQUERY)
    assert con.execute(sql).fetchone() == (1,)


def test_model_sql_cast_of_int_column_is_untouched_on_both_models():
    schema = {"a": ColumnType.INT}
    sql = "SELECT CAST(a AS INT) FROM t"
    assert model_sql(sql, schema, MODEL_ATHENA) == model_sql(sql, schema, MODEL_BIGQUERY)


# --- model_sql: R004/R005 ORDER BY NULL defaults -----------------------


def test_model_sql_order_by_asc_nulls_last_on_athena_first_on_bigquery():
    schema = {"a": ColumnType.INT}
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT),))
    con = _connect_with(table, [{"a": 1}, {"a": None}, {"a": 2}])
    athena_sql = model_sql("SELECT a FROM t ORDER BY a", schema, MODEL_ATHENA)
    bigquery_sql = model_sql("SELECT a FROM t ORDER BY a", schema, MODEL_BIGQUERY)
    assert con.execute(athena_sql).fetchall() == [(1,), (2,), (None,)]
    assert con.execute(bigquery_sql).fetchall() == [(None,), (1,), (2,)]


def test_model_sql_order_by_desc_nulls_first_on_athena_last_on_bigquery():
    schema = {"a": ColumnType.INT}
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT),))
    con = _connect_with(table, [{"a": 1}, {"a": None}, {"a": 2}])
    athena_sql = model_sql("SELECT a FROM t ORDER BY a DESC", schema, MODEL_ATHENA)
    bigquery_sql = model_sql("SELECT a FROM t ORDER BY a DESC", schema, MODEL_BIGQUERY)
    assert con.execute(athena_sql).fetchall() == [(None,), (2,), (1,)]
    assert con.execute(bigquery_sql).fetchall() == [(2,), (1,), (None,)]


def test_model_sql_order_by_overwrites_explicit_nulls_clause():
    # Documented limitation (docs/ENGINE_MODELS.md): the model always shows
    # "what happens with no explicit clause," even if the query pinned one
    # explicitly -- so an explicit "NULLS FIRST" on an ASC order is still
    # forced to Athena's NULLS-LAST default when actually executed.
    schema = {"a": ColumnType.INT}
    table = TableSpec(name="t", columns=(ColumnSpec("a", ColumnType.INT),))
    con = _connect_with(table, [{"a": 1}, {"a": None}, {"a": 2}])
    sql = model_sql("SELECT a FROM t ORDER BY a NULLS FIRST", schema, MODEL_ATHENA)
    assert con.execute(sql).fetchall() == [(1,), (2,), (None,)]


# --- model_sql: prepend_columns and errors -----------------------------


def test_model_sql_prepend_columns_are_inserted_before_the_select_list_in_order():
    schema = {"a": ColumnType.INT}
    sql = model_sql("SELECT a FROM t", schema, MODEL_ATHENA, prepend_columns=("x", "y"))
    select_clause = sql.split("FROM")[0]
    assert select_clause.index("x") < select_clause.index("y") < select_clause.index("a")


def test_model_sql_unknown_model_raises_model_error():
    with pytest.raises(ModelError, match="Unknown model"):
        model_sql("SELECT 1", {}, "snowflake")


def test_model_sql_unparseable_sql_raises_model_error():
    with pytest.raises(ModelError, match="Could not parse"):
        model_sql("SELECT FROM FROM FROM", {}, MODEL_ATHENA)


def test_model_sql_non_select_statement_raises_model_error():
    with pytest.raises(ModelError, match="single SELECT statement"):
        model_sql("INSERT INTO t VALUES (1)", {}, MODEL_ATHENA)


def test_model_sql_unknown_source_engine_raises():
    from sql_parity_lab.dialects import UnsupportedEngineError

    with pytest.raises(UnsupportedEngineError):
        model_sql("SELECT 1", {}, MODEL_ATHENA, source_engine="snowflake")


# --- applicable_rule_ids ------------------------------------------------


def test_applicable_rule_ids_int_division_flags_r001_and_r002():
    schema = {"a": ColumnType.INT, "b": ColumnType.INT}
    assert applicable_rule_ids("SELECT a / b FROM t", schema) == ("R001", "R002")


def test_applicable_rule_ids_float_division_flags_only_r002():
    schema = {"a": ColumnType.FLOAT, "b": ColumnType.FLOAT}
    assert applicable_rule_ids("SELECT a / b FROM t", schema) == ("R002",)


def test_applicable_rule_ids_unresolvable_division_flags_nothing():
    schema = {"a": ColumnType.INT, "s": ColumnType.STRING}
    assert applicable_rule_ids("SELECT a / LENGTH(s) FROM t", schema) == ()


def test_applicable_rule_ids_cast_float_to_int_flags_r003():
    schema = {"x": ColumnType.FLOAT}
    assert applicable_rule_ids("SELECT CAST(x AS INT) FROM t", schema) == ("R003",)


def test_applicable_rule_ids_order_by_asc_flags_r004():
    assert applicable_rule_ids("SELECT a FROM t ORDER BY a", {}) == ("R004",)


def test_applicable_rule_ids_order_by_desc_flags_r005():
    assert applicable_rule_ids("SELECT a FROM t ORDER BY a DESC", {}) == ("R005",)


def test_applicable_rule_ids_clean_query_is_empty():
    assert applicable_rule_ids("SELECT a, b FROM t", {"a": ColumnType.INT, "b": ColumnType.INT}) == ()


def test_applicable_rule_ids_sorted_and_deduplicated():
    schema = {"a": ColumnType.INT, "b": ColumnType.INT}
    ids = applicable_rule_ids("SELECT a / b, a / b FROM t ORDER BY a DESC", schema)
    assert ids == ("R001", "R002", "R005")


def test_applicable_rule_ids_unparseable_sql_raises_model_error():
    with pytest.raises(ModelError, match="Could not parse"):
        applicable_rule_ids("SELECT FROM FROM FROM", {})


# --- query_has_order_by --------------------------------------------------


def test_query_has_order_by_true_when_present():
    assert query_has_order_by("SELECT a FROM t ORDER BY a") is True


def test_query_has_order_by_false_when_absent():
    assert query_has_order_by("SELECT a FROM t") is False


def test_query_has_order_by_unparseable_sql_raises_model_error():
    with pytest.raises(ModelError, match="Could not parse"):
        query_has_order_by("SELECT FROM FROM FROM")
