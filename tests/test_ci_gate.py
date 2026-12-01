"""Tests for sql_parity_lab.ci_gate: the Phase 4 combined pass/fail verdict.

These run the real detector, the real DuckDB engine models, and the real
cost estimator end to end (nothing in sql_parity_lab is mocked), since the
whole point of this module is combining those three real signals into one
verdict. Known seed/row combinations here are the same ones already
established as reproducible in tests/test_diff.py.
"""

from __future__ import annotations

import json

import pytest

from sql_parity_lab.ci_gate import (
    GateConfig,
    GateQueryConfig,
    GateQueryResult,
    TableConfig,
    load_gate_config,
    run_gate_config,
    run_gate_query,
)
from sql_parity_lab.gen.schema import ColumnType, parse_schema

EXAMPLE_CONFIG_PATH = "examples/ci_gate_example.json"


# ---------------------------------------------------------------------------
# run_gate_query: parity signal
# ---------------------------------------------------------------------------


def test_run_gate_query_flags_newly_introduced_rule():
    result = run_gate_query(name="q", before_sql="SELECT a FROM t", after_sql="SELECT a / b FROM t")
    assert result.new_rule_ids == ("R001",)
    assert result.passed is False


def test_run_gate_query_does_not_reflag_a_rule_present_before_and_after():
    result = run_gate_query(name="q", before_sql="SELECT a / b FROM t", after_sql="SELECT a / b, 1 FROM t")
    assert result.new_rule_ids == ()


def test_run_gate_query_clean_change_passes():
    result = run_gate_query(name="q", before_sql="SELECT a FROM t", after_sql="SELECT a, b FROM t")
    assert result.new_rule_ids == ()
    assert result.passed is True


def test_run_gate_query_without_table_skips_divergence_and_cost():
    result = run_gate_query(name="q", before_sql="SELECT a FROM t", after_sql="SELECT a, b FROM t")
    assert result.diff_before is None
    assert result.diff_after is None
    assert result.cost is None
    assert result.newly_diverges is False
    assert result.cost_regression is False


# ---------------------------------------------------------------------------
# run_gate_query: engine-model divergence signal
# ---------------------------------------------------------------------------


def test_run_gate_query_flags_newly_introduced_divergence():
    table = parse_schema("a:int,b:int")
    # seed=2, rows=3 is a known, reproducible int-division divergence
    # (see tests/test_diff.py::test_run_diff_int_division_diverges_with_known_seed).
    result = run_gate_query(
        name="q",
        before_sql="SELECT a FROM t",
        after_sql="SELECT a / b FROM t",
        table=table,
        row_count=1_000_000,
        rows=3,
        seed=2,
    )
    assert result.newly_diverges is True
    assert result.passed is False


def test_run_gate_query_does_not_reflag_divergence_present_before_and_after():
    table = parse_schema("a:int,b:int")
    result = run_gate_query(
        name="q",
        before_sql="SELECT a / b FROM t",
        after_sql="SELECT a / b, 1 FROM t",
        table=table,
        row_count=1_000_000,
        rows=3,
        seed=2,
    )
    assert result.diff_before.diverges is True
    assert result.diff_after.diverges is True
    assert result.newly_diverges is False


def test_run_gate_query_both_engines_erroring_is_not_a_divergence():
    table = parse_schema("a:int,b:int")
    # seed=7, rows=3 is a known case where both models raise (see test_diff.py).
    result = run_gate_query(
        name="q",
        before_sql="SELECT a FROM t",
        after_sql="SELECT a / b FROM t",
        table=table,
        row_count=1_000_000,
        rows=3,
        seed=7,
    )
    assert result.diff_after.athena_error is not None
    assert result.diff_after.bigquery_error is not None
    assert result.newly_diverges is False


# ---------------------------------------------------------------------------
# run_gate_query: cost regression signal
# ---------------------------------------------------------------------------


def test_run_gate_query_flags_cost_regression():
    table = parse_schema("a:int,b:int")
    result = run_gate_query(
        name="q",
        before_sql="SELECT a FROM t",
        after_sql="SELECT a, b FROM t",
        table=table,
        row_count=1_000_000,
    )
    assert result.cost.before.bytes_scanned == 8_000_000
    assert result.cost.after.bytes_scanned == 16_000_000
    assert result.cost_regression is True
    assert result.passed is False


def test_run_gate_query_cost_growth_within_threshold_passes():
    table = parse_schema("a:int,b:int")
    result = run_gate_query(
        name="q",
        before_sql="SELECT a FROM t",
        after_sql="SELECT a, b FROM t",
        table=table,
        row_count=1_000_000,
        threshold_pct=200,
    )
    assert result.cost_regression is False
    assert result.passed is True


def test_run_gate_query_shrinking_cost_is_not_a_regression():
    table = parse_schema("a:int,b:int")
    result = run_gate_query(
        name="q",
        before_sql="SELECT a, b FROM t",
        after_sql="SELECT a FROM t",
        table=table,
        row_count=1_000_000,
    )
    assert result.cost.bytes_delta < 0
    assert result.cost_regression is False


# ---------------------------------------------------------------------------
# run_gate_query: error paths
# ---------------------------------------------------------------------------


def test_run_gate_query_unparseable_after_sql_records_diff_and_cost_errors():
    table = parse_schema("a:int,b:int")
    result = run_gate_query(
        name="q",
        before_sql="SELECT a FROM t",
        after_sql="SELECT FROM FROM FROM",
        table=table,
        row_count=1000,
    )
    assert any(e.startswith("diff:") for e in result.errors)
    assert any(e.startswith("cost:") for e in result.errors)
    assert result.passed is False


def test_run_gate_query_bad_avg_bytes_column_records_cost_error_only():
    table = parse_schema("a:int,b:int")
    result = run_gate_query(
        name="q",
        before_sql="SELECT a FROM t",
        after_sql="SELECT a, b FROM t",
        table=table,
        row_count=1000,
        avg_bytes={"zzz": 5},
    )
    assert len(result.errors) == 1
    assert result.errors[0].startswith("cost:")
    assert "zzz" in result.errors[0]
    # The divergence signal does not depend on avg_bytes, so it still ran.
    assert result.diff_before is not None
    assert result.diff_after is not None
    assert result.passed is False


def test_run_gate_query_bad_partition_column_records_cost_error():
    table = parse_schema("a:int,b:int")
    result = run_gate_query(
        name="q",
        before_sql="SELECT a FROM t",
        after_sql="SELECT a, b FROM t",
        table=table,
        row_count=1000,
        partition_column="zzz",
    )
    assert any("zzz" in e and e.startswith("cost:") for e in result.errors)
    assert result.passed is False


# ---------------------------------------------------------------------------
# GateQueryResult.passed
# ---------------------------------------------------------------------------


def test_gate_query_result_errors_force_fail_even_with_otherwise_clean_signals():
    result = GateQueryResult(
        name="q",
        new_rule_ids=(),
        diff_before=None,
        diff_after=None,
        cost=None,
        errors=("diff: boom",),
    )
    assert result.passed is False


def test_gate_query_result_newly_diverges_false_when_either_diff_is_none():
    result = GateQueryResult(name="q", new_rule_ids=(), diff_before=None, diff_after=None, cost=None)
    assert result.newly_diverges is False


def test_gate_query_result_cost_regression_false_when_cost_is_none():
    result = GateQueryResult(name="q", new_rule_ids=(), diff_before=None, diff_after=None, cost=None)
    assert result.cost_regression is False


# ---------------------------------------------------------------------------
# TableConfig
# ---------------------------------------------------------------------------


def test_table_config_table_spec_parses_schema():
    config = TableConfig(name="orders", schema="a:int,b:int,dt:string", row_count=1000)
    spec = config.table_spec()
    assert spec.column_names() == ("a", "b", "dt")
    assert spec.columns[0].type == ColumnType.INT


def test_table_config_defaults():
    config = TableConfig(name="orders", schema="a:int", row_count=10)
    assert config.avg_bytes == {}
    assert config.partition_column is None
    assert config.partitions == 1


# ---------------------------------------------------------------------------
# load_gate_config
# ---------------------------------------------------------------------------


def test_load_gate_config_parses_the_checked_in_example():
    config = load_gate_config(EXAMPLE_CONFIG_PATH)
    assert set(config.tables) == {"orders", "ratios"}
    assert len(config.queries) == 2
    assert [q.name for q in config.queries] == ["reorder_columns", "add_filter"]

    orders = config.tables["orders"]
    assert orders.schema == "a:int,b:int,dt:string"
    assert orders.row_count == 1_000_000
    assert orders.partition_column == "dt"
    assert orders.partitions == 365

    reorder = config.queries[0]
    assert reorder.table == "orders"
    assert reorder.before_sql == "SELECT a, b FROM t WHERE dt = '2024-01-01'"
    assert reorder.threshold_pct == 10


def test_load_gate_config_applies_per_query_defaults():
    config = load_gate_config(EXAMPLE_CONFIG_PATH)
    add_filter = config.queries[1]
    # add_filter only overrides rows/seed in the example file.
    assert add_filter.rows == 30
    assert add_filter.seed == 1
    assert add_filter.threshold_pct == 0.0
    assert add_filter.source == "athena"


def test_load_gate_config_empty_object_is_an_empty_config(tmp_path):
    config_path = tmp_path / "empty.json"
    config_path.write_text("{}", encoding="utf-8")
    config = load_gate_config(config_path)
    assert config.tables == {}
    assert config.queries == ()


def test_load_gate_config_invalid_json_raises_value_error(tmp_path):
    config_path = tmp_path / "bad.json"
    config_path.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        load_gate_config(config_path)


def test_load_gate_config_non_object_top_level_raises_value_error(tmp_path):
    config_path = tmp_path / "list.json"
    config_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="top-level JSON must be an object"):
        load_gate_config(config_path)


def test_load_gate_config_table_missing_required_field_raises_value_error(tmp_path):
    config_path = tmp_path / "bad_table.json"
    config_path.write_text(json.dumps({"tables": {"t": {"row_count": 10}}, "queries": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="missing required field 'schema'"):
        load_gate_config(config_path)


def test_load_gate_config_query_missing_required_field_raises_value_error(tmp_path):
    config_path = tmp_path / "bad_query.json"
    data = {
        "tables": {"t": {"schema": "a:int", "row_count": 10}},
        "queries": [{"table": "t", "before_sql": "SELECT a FROM t", "after_sql": "SELECT a FROM t"}],
    }
    config_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="missing required field 'name'"):
        load_gate_config(config_path)


def test_load_gate_config_undeclared_table_reference_raises_value_error(tmp_path):
    config_path = tmp_path / "bad_ref.json"
    data = {
        "tables": {},
        "queries": [
            {"name": "q", "table": "missing", "before_sql": "SELECT a FROM t", "after_sql": "SELECT a FROM t"}
        ],
    }
    config_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="undeclared table 'missing'"):
        load_gate_config(config_path)


def test_load_gate_config_accepts_path_object(tmp_path):
    config_path = tmp_path / "ok.json"
    config_path.write_text(json.dumps({"tables": {}, "queries": []}), encoding="utf-8")
    config = load_gate_config(config_path)  # tmp_path / "ok.json" is a Path, not a str
    assert config == GateConfig(tables={}, queries=())


# ---------------------------------------------------------------------------
# run_gate_config
# ---------------------------------------------------------------------------


def test_run_gate_config_runs_every_declared_query_pair_in_order():
    config = load_gate_config(EXAMPLE_CONFIG_PATH)
    results = run_gate_config(config)
    assert [r.name for r in results] == ["reorder_columns", "add_filter"]
    assert all(r.passed for r in results)


def test_run_gate_config_empty_queries_returns_empty_list():
    results = run_gate_config(GateConfig(tables={}, queries=()))
    assert results == []


def test_run_gate_config_passes_through_per_query_threshold():
    # reorder_columns declares threshold_pct=10 and doesn't actually grow
    # cost (same two columns, just reordered), so it should pass regardless.
    config = load_gate_config(EXAMPLE_CONFIG_PATH)
    results = run_gate_config(config)
    reorder_result = results[0]
    assert reorder_result.cost_threshold_pct == 10
    assert reorder_result.cost.bytes_delta == 0
