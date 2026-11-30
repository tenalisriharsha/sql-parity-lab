"""Tests for sql_parity_lab.cost.compare: the before/after cost-regression
comparator built on top of the bytes-scanned estimator.
"""

from __future__ import annotations

import pytest

from sql_parity_lab.cost.compare import CostComparison, compare_cost
from sql_parity_lab.cost.estimator import CostEstimate, build_table_stats
from sql_parity_lab.gen.schema import parse_schema


def _estimate(bytes_scanned: int) -> CostEstimate:
    return CostEstimate(
        sql="",
        referenced_columns=(),
        partition_pruned=False,
        bytes_scanned=bytes_scanned,
        athena_usd=0.0,
        bigquery_usd=0.0,
    )


def test_bytes_delta_is_after_minus_before():
    comparison = CostComparison(before=_estimate(1000), after=_estimate(1500))
    assert comparison.bytes_delta == 500


def test_bytes_delta_can_be_negative_for_an_improvement():
    comparison = CostComparison(before=_estimate(1500), after=_estimate(1000))
    assert comparison.bytes_delta == -500


def test_usd_deltas_are_after_minus_before():
    before = CostEstimate(sql="", referenced_columns=(), partition_pruned=False, bytes_scanned=0, athena_usd=1.0, bigquery_usd=2.0)
    after = CostEstimate(sql="", referenced_columns=(), partition_pruned=False, bytes_scanned=0, athena_usd=1.5, bigquery_usd=1.5)
    comparison = CostComparison(before=before, after=after)
    assert comparison.athena_usd_delta == pytest.approx(0.5)
    assert comparison.bigquery_usd_delta == pytest.approx(-0.5)


def test_is_regression_true_when_growth_exceeds_threshold():
    comparison = CostComparison(before=_estimate(1000), after=_estimate(1200))  # +20%
    assert comparison.is_regression(threshold_pct=10) is True


def test_is_regression_false_when_growth_is_below_threshold():
    comparison = CostComparison(before=_estimate(1000), after=_estimate(1050))  # +5%
    assert comparison.is_regression(threshold_pct=10) is False


def test_is_regression_false_when_growth_exactly_equals_threshold():
    comparison = CostComparison(before=_estimate(1000), after=_estimate(1100))  # exactly +10%
    assert comparison.is_regression(threshold_pct=10) is False


def test_is_regression_default_threshold_is_zero_so_any_growth_counts():
    comparison = CostComparison(before=_estimate(1000), after=_estimate(1001))
    assert comparison.is_regression() is True


def test_is_regression_false_for_equal_bytes_scanned():
    comparison = CostComparison(before=_estimate(1000), after=_estimate(1000))
    assert comparison.is_regression() is False


def test_is_regression_false_for_a_shrinking_query():
    comparison = CostComparison(before=_estimate(1000), after=_estimate(500))
    assert comparison.is_regression() is False


def test_is_regression_before_zero_and_after_zero_is_not_a_regression():
    comparison = CostComparison(before=_estimate(0), after=_estimate(0))
    assert comparison.is_regression() is False


def test_is_regression_before_zero_and_after_nonzero_is_always_a_regression():
    # Percentage growth from zero is undefined, so any bytes scanned "after"
    # counts as a regression, even with a very high threshold.
    comparison = CostComparison(before=_estimate(0), after=_estimate(1))
    assert comparison.is_regression(threshold_pct=1000) is True


def test_compare_cost_end_to_end_detects_a_real_regression():
    table = parse_schema("a:int,b:int,dt:string")
    stats = build_table_stats(table, 1_000_000, partition_column="dt", partition_count=100)
    comparison = compare_cost(
        "SELECT a FROM t WHERE dt = '2024-01-01'",  # partition-pruned, one column
        "SELECT * FROM t",  # full scan, every column
        stats,
    )
    assert comparison.bytes_delta > 0
    assert comparison.is_regression() is True
    assert comparison.before.partition_pruned is True
    assert comparison.after.partition_pruned is False


def test_compare_cost_end_to_end_identical_queries_show_no_regression():
    table = parse_schema("a:int,b:int")
    stats = build_table_stats(table, 1000)
    comparison = compare_cost("SELECT a FROM t", "SELECT a FROM t", stats)
    assert comparison.bytes_delta == 0
    assert comparison.is_regression() is False


def test_compare_cost_unparseable_after_sql_raises_value_error():
    table = parse_schema("a:int")
    stats = build_table_stats(table, 10)
    with pytest.raises(ValueError, match="Could not parse SQL as athena"):
        compare_cost("SELECT a FROM t", "SELECT FROM FROM FROM", stats)


def test_compare_cost_unparseable_before_sql_raises_value_error():
    table = parse_schema("a:int")
    stats = build_table_stats(table, 10)
    with pytest.raises(ValueError, match="Could not parse SQL as athena"):
        compare_cost("SELECT FROM FROM FROM", "SELECT a FROM t", stats)


def test_compare_cost_accepts_bigquery_source_engine():
    table = parse_schema("a:int,b:int")
    stats = build_table_stats(table, 100)
    comparison = compare_cost("SELECT a FROM t", "SELECT a, b FROM t", stats, source_engine="bigquery")
    assert comparison.bytes_delta == 8 * 100
