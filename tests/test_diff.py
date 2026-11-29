"""Tests for sql_parity_lab.diff: the differential runner.

These run the real generator, the real DuckDB engine models, and a real
in-memory DuckDB database end to end (nothing in sql_parity_lab is
mocked), since the whole point of this module is that it actually
executes a query under both models and reports real divergences.
"""

from __future__ import annotations

import pytest

from sql_parity_lab.diff import DiffResult, RowDiff, run_diff
from sql_parity_lab.engines.duckdb_engine import ModelError
from sql_parity_lab.gen.schema import parse_schema


def test_run_diff_is_deterministic_for_same_seed():
    table = parse_schema("a:int,b:int")
    first = run_diff("SELECT a / b FROM t", table, n_rows=10, seed=7)
    second = run_diff("SELECT a / b FROM t", table, n_rows=10, seed=7)
    assert first.row_diffs == second.row_diffs
    assert first.athena_error == second.athena_error
    assert first.bigquery_error == second.bigquery_error


def test_run_diff_different_seeds_can_produce_different_results():
    table = parse_schema("a:int,b:int")
    results = {run_diff("SELECT a / b FROM t", table, n_rows=5, seed=s).row_diffs for s in range(10)}
    assert len(results) > 1


def test_run_diff_reports_row_count():
    table = parse_schema("a:int")
    result = run_diff("SELECT a FROM t", table, n_rows=15, seed=0)
    assert result.row_count == 15


def test_run_diff_int_division_diverges_with_known_seed():
    # seed=2, rows=3 for schema a:int,b:int is a known, reproducible
    # int-division divergence (no row hits b=0, so no error path).
    table = parse_schema("a:int,b:int")
    result = run_diff("SELECT a / b FROM t", table, n_rows=3, seed=2)
    assert result.diverges is True
    assert len(result.row_diffs) >= 1
    assert "R001" in result.applicable_rule_ids
    assert result.athena_error is None
    assert result.bigquery_error is None


def test_run_diff_clean_query_never_diverges():
    table = parse_schema("a:int,b:int")
    result = run_diff("SELECT a, b FROM t", table, n_rows=20, seed=0)
    assert result.applicable_rule_ids == ()
    assert result.diverges is False
    assert result.row_diffs == ()


def test_run_diff_int_division_by_zero_both_models_error_and_do_not_diverge():
    # seed=7, rows=3 for schema a:int,b:int is a known, reproducible case
    # where a generated row has b=0: both models raise, so the engines
    # agree the query errors -- not a parity trap per DiffResult.diverges.
    table = parse_schema("a:int,b:int")
    result = run_diff("SELECT a / b FROM t", table, n_rows=3, seed=7)
    assert result.athena_error is not None
    assert result.bigquery_error is not None
    assert result.diverges is False


def test_run_diff_float_division_by_zero_only_one_model_errors_and_diverges():
    table = parse_schema("a:int,y:float")
    # Force a zero divisor deterministically via a direct schema/row rather
    # than relying on hypothesis to hit it: run against many seeds and take
    # the first that produces a y=0.0 row, since generate_rows always mixes
    # in the 0.0 edge case for a float column over enough rows.
    found = None
    for seed in range(20):
        result = run_diff("SELECT a / y FROM t", table, n_rows=50, seed=seed)
        if (result.athena_error is None) != (result.bigquery_error is None):
            found = result
            break
    assert found is not None, "expected at least one seed to hit a float-divide-by-zero divergence"
    assert found.diverges is True


def test_run_diff_cast_rounding_diverges_with_known_seed():
    table = parse_schema("x:float")
    result = run_diff("SELECT CAST(x AS INT) FROM t", table, n_rows=5, seed=1)
    assert "R003" in result.applicable_rule_ids
    assert result.diverges is True


def test_run_diff_order_by_null_default_diverges_with_known_seed():
    table = parse_schema("a:int")
    result = run_diff("SELECT a FROM t ORDER BY a", table, n_rows=8, seed=1)
    assert "R004" in result.applicable_rule_ids
    assert result.diverges is True


def test_run_diff_row_diffs_align_with_declared_columns_for_order_by_query():
    # DiffResult.columns documents the query's own projected columns (the
    # internal __rid alignment column is explicitly excluded -- see
    # load_table's docstring). A RowDiff's athena_row/bigquery_row should
    # therefore be exactly as wide as DiffResult.columns for every
    # reported row, including rows from an ORDER BY query compared
    # positionally.
    table = parse_schema("a:int")
    result = run_diff("SELECT a FROM t ORDER BY a", table, n_rows=8, seed=1)
    assert result.row_diffs, "expected at least one divergence for this known seed"
    for row_diff in result.row_diffs:
        if row_diff.athena_row is not None:
            assert len(row_diff.athena_row) == len(result.columns)
        if row_diff.bigquery_row is not None:
            assert len(row_diff.bigquery_row) == len(result.columns)
    # Pin the actual values too, not just the width: a leading __rid column
    # (e.g. row_index 0-7) stripped incorrectly would still happen to leave
    # a 1-wide tuple on some rows, so the width check alone can't catch every
    # misalignment. These are the real "a" values for this known seed.
    assert result.row_diffs[0].athena_row == (-999999,)
    assert result.row_diffs[0].bigquery_row == (None,)
    assert result.row_diffs[-1].athena_row == (None,)
    assert result.row_diffs[-1].bigquery_row == (788097,)


def test_run_diff_unparseable_sql_raises_model_error():
    table = parse_schema("a:int")
    with pytest.raises(ModelError):
        run_diff("SELECT FROM FROM FROM", table, n_rows=5)


def test_run_diff_non_select_statement_raises_model_error():
    table = parse_schema("a:int")
    with pytest.raises(ModelError):
        run_diff("INSERT INTO t VALUES (1)", table, n_rows=5)


def test_diff_result_diverges_true_when_only_one_model_errors():
    result = DiffResult(
        sql="SELECT 1",
        athena_sql="SELECT 1",
        bigquery_sql="SELECT 1",
        columns=("x",),
        row_count=1,
        row_diffs=(),
        applicable_rule_ids=(),
        athena_error="boom",
        bigquery_error=None,
    )
    assert result.diverges is True


def test_diff_result_diverges_false_when_both_models_error_even_with_different_messages():
    result = DiffResult(
        sql="SELECT 1",
        athena_sql="SELECT 1",
        bigquery_sql="SELECT 1",
        columns=("x",),
        row_count=1,
        row_diffs=(),
        applicable_rule_ids=(),
        athena_error="athena boom",
        bigquery_error="bigquery boom",
    )
    assert result.diverges is False


def test_diff_result_diverges_true_when_row_diffs_present_and_no_errors():
    result = DiffResult(
        sql="SELECT 1",
        athena_sql="SELECT 1",
        bigquery_sql="SELECT 1",
        columns=("x",),
        row_count=1,
        row_diffs=(RowDiff(row_index=0, athena_row=(1,), bigquery_row=(2,)),),
        applicable_rule_ids=(),
        athena_error=None,
        bigquery_error=None,
    )
    assert result.diverges is True


def test_diff_result_diverges_false_when_no_errors_and_no_row_diffs():
    result = DiffResult(
        sql="SELECT 1",
        athena_sql="SELECT 1",
        bigquery_sql="SELECT 1",
        columns=("x",),
        row_count=1,
        row_diffs=(),
        applicable_rule_ids=(),
        athena_error=None,
        bigquery_error=None,
    )
    assert result.diverges is False
