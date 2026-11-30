"""Tests for sql_parity_lab.cost.estimator: bytes-scanned estimation for a
query against declared table statistics (see docs/COST_MODEL.md for the
column-pruning and partition-pruning behavior this exercises).
"""

from __future__ import annotations

import pytest

from sql_parity_lab.cost.estimator import (
    DEFAULT_AVG_BYTES,
    ColumnStats,
    TableStats,
    build_table_stats,
    estimate_cost,
)
from sql_parity_lab.cost.pricing import athena_cost_usd, bigquery_cost_usd
from sql_parity_lab.gen.schema import ColumnType, parse_schema


def test_default_avg_bytes_matches_documented_physical_widths():
    assert DEFAULT_AVG_BYTES[ColumnType.INT] == 8
    assert DEFAULT_AVG_BYTES[ColumnType.FLOAT] == 8
    assert DEFAULT_AVG_BYTES[ColumnType.TIMESTAMP] == 8
    assert DEFAULT_AVG_BYTES[ColumnType.STRING] == 16
    assert DEFAULT_AVG_BYTES[ColumnType.ARRAY_INT] == 32


def test_build_table_stats_fills_in_defaults_for_every_column():
    table = parse_schema("a:int,b:string")
    stats = build_table_stats(table, 1000)
    assert stats.avg_bytes_by_column() == {"a": 8, "b": 16}
    assert stats.row_count == 1000
    assert stats.partition_column is None
    assert stats.partition_count == 1


def test_build_table_stats_avg_bytes_override_wins_over_default():
    table = parse_schema("a:string")
    stats = build_table_stats(table, 10, avg_bytes={"a": 100})
    assert stats.avg_bytes_by_column() == {"a": 100}


def test_build_table_stats_unknown_avg_bytes_column_raises():
    table = parse_schema("a:int")
    with pytest.raises(ValueError, match=r"avg_bytes names column\(s\) not in the table schema.*zzz"):
        build_table_stats(table, 10, avg_bytes={"zzz": 5})


def test_build_table_stats_unknown_partition_column_raises():
    table = parse_schema("a:int")
    with pytest.raises(ValueError, match="partition_column 'zzz' is not in the table schema"):
        build_table_stats(table, 10, partition_column="zzz")


def test_build_table_stats_partition_count_below_one_raises():
    table = parse_schema("a:int")
    with pytest.raises(ValueError, match="partition_count must be >= 1"):
        build_table_stats(table, 10, partition_count=0)


def test_build_table_stats_accepts_valid_partition_column():
    table = parse_schema("a:int,dt:string")
    stats = build_table_stats(table, 10, partition_column="dt", partition_count=5)
    assert stats.partition_column == "dt"
    assert stats.partition_count == 5


def test_column_stats_is_a_plain_name_bytes_pair():
    cs = ColumnStats(name="a", avg_bytes=8)
    assert cs.name == "a"
    assert cs.avg_bytes == 8


def test_estimate_cost_bills_only_referenced_columns():
    table = parse_schema("a:int,b:int")
    stats = build_table_stats(table, 1000)
    result = estimate_cost("SELECT a FROM t", stats)
    assert result.referenced_columns == ("a",)
    assert result.bytes_scanned == 8 * 1000


def test_estimate_cost_bills_columns_referenced_anywhere_in_the_query():
    table = parse_schema("a:int,b:int,c:int")
    stats = build_table_stats(table, 100)
    result = estimate_cost("SELECT a FROM t WHERE b > 0 ORDER BY c", stats)
    assert result.referenced_columns == ("a", "b", "c")
    assert result.bytes_scanned == 8 * 3 * 100


def test_estimate_cost_star_projection_bills_every_column():
    table = parse_schema("a:int,b:string")
    stats = build_table_stats(table, 10)
    result = estimate_cost("SELECT * FROM t", stats)
    assert set(result.referenced_columns) == {"a", "b"}
    assert result.bytes_scanned == (8 + 16) * 10


def test_estimate_cost_qualified_star_projection_bills_every_column():
    table = parse_schema("a:int,b:string")
    stats = build_table_stats(table, 10)
    result = estimate_cost("SELECT t.* FROM t", stats)
    assert set(result.referenced_columns) == {"a", "b"}
    assert result.bytes_scanned == (8 + 16) * 10


def test_estimate_cost_bare_count_star_bills_zero_column_bytes():
    table = parse_schema("a:int,b:int")
    stats = build_table_stats(table, 1_000_000)
    result = estimate_cost("SELECT COUNT(*) FROM t", stats)
    assert result.referenced_columns == ()
    assert result.bytes_scanned == 0


def test_estimate_cost_partition_equality_predicate_prunes():
    table = parse_schema("a:int,dt:string")
    stats = build_table_stats(table, 1000, partition_column="dt", partition_count=10)
    result = estimate_cost("SELECT a FROM t WHERE dt = '2024-01-01'", stats)
    assert result.partition_pruned is True
    assert result.bytes_scanned == (8 * 1000) // 10


def test_estimate_cost_partition_equality_predicate_prunes_with_literal_on_the_left():
    table = parse_schema("a:int,dt:string")
    stats = build_table_stats(table, 1000, partition_column="dt", partition_count=10)
    result = estimate_cost("SELECT a FROM t WHERE '2024-01-01' = dt", stats)
    assert result.partition_pruned is True
    assert result.bytes_scanned == (8 * 1000) // 10


def test_estimate_cost_partition_column_itself_is_never_billed():
    table = parse_schema("a:int,dt:string")
    stats = build_table_stats(table, 1000, partition_column="dt", partition_count=10)
    result = estimate_cost("SELECT dt, a FROM t WHERE dt = '2024-01-01'", stats)
    assert set(result.referenced_columns) == {"a", "dt"}
    assert result.bytes_scanned == (8 * 1000) // 10  # only 'a' is billed, 'dt' is not


def test_estimate_cost_or_guarded_partition_predicate_does_not_prune():
    table = parse_schema("a:int,dt:string")
    stats = build_table_stats(table, 1000, partition_column="dt", partition_count=10)
    result = estimate_cost("SELECT a FROM t WHERE dt = '2024-01-01' OR a = 1", stats)
    assert result.partition_pruned is False
    assert result.bytes_scanned == 8 * 1000


def test_estimate_cost_range_predicate_does_not_prune():
    table = parse_schema("a:int,dt:string")
    stats = build_table_stats(table, 1000, partition_column="dt", partition_count=10)
    result = estimate_cost("SELECT a FROM t WHERE dt >= '2024-01-01'", stats)
    assert result.partition_pruned is False
    assert result.bytes_scanned == 8 * 1000


def test_estimate_cost_equality_buried_in_a_function_call_does_not_prune():
    table = parse_schema("a:int,dt:string")
    stats = build_table_stats(table, 1000, partition_column="dt", partition_count=10)
    result = estimate_cost("SELECT a FROM t WHERE DATE(dt) = '2024-01-01'", stats)
    assert result.partition_pruned is False
    assert result.bytes_scanned == 8 * 1000


def test_estimate_cost_no_partition_column_declared_never_prunes():
    table = parse_schema("a:int,dt:string")
    stats = build_table_stats(table, 1000)
    result = estimate_cost("SELECT a FROM t WHERE dt = '2024-01-01'", stats)
    assert result.partition_pruned is False
    # With no declared partition column, 'dt' is just a regular referenced
    # column (referenced in WHERE) and gets billed like any other: a(8) + dt(16).
    assert result.bytes_scanned == (8 + 16) * 1000


def test_estimate_cost_dollar_costs_match_pricing_module():
    table = parse_schema("a:int")
    stats = build_table_stats(table, 1_000_000_000)
    result = estimate_cost("SELECT a FROM t", stats)
    assert result.athena_usd == athena_cost_usd(result.bytes_scanned)
    assert result.bigquery_usd == bigquery_cost_usd(result.bytes_scanned)


def test_estimate_cost_avg_bytes_override_changes_the_estimate():
    table = parse_schema("a:string")
    default_stats = build_table_stats(table, 10)
    overridden_stats = build_table_stats(table, 10, avg_bytes={"a": 1000})
    default_result = estimate_cost("SELECT a FROM t", default_stats)
    overridden_result = estimate_cost("SELECT a FROM t", overridden_stats)
    assert overridden_result.bytes_scanned == 1000 * 10
    assert overridden_result.bytes_scanned > default_result.bytes_scanned


def test_estimate_cost_accepts_bigquery_source_engine():
    table = parse_schema("a:int,b:int")
    stats = build_table_stats(table, 100)
    result = estimate_cost("SELECT a FROM t", stats, source_engine="bigquery")
    assert result.referenced_columns == ("a",)
    assert result.bytes_scanned == 8 * 100


def test_estimate_cost_unparseable_sql_raises_value_error_naming_the_engine():
    table = parse_schema("a:int")
    stats = build_table_stats(table, 10)
    with pytest.raises(ValueError, match="Could not parse SQL as athena"):
        estimate_cost("SELECT FROM FROM FROM", stats)


def test_estimate_cost_result_preserves_original_sql_text():
    table = parse_schema("a:int")
    stats = build_table_stats(table, 10)
    sql = "SELECT a FROM t"
    result = estimate_cost(sql, stats)
    assert result.sql == sql


def test_table_stats_is_constructible_directly_without_the_builder():
    table = parse_schema("a:int")
    stats = TableStats(table=table, row_count=5, column_stats=(ColumnStats(name="a", avg_bytes=8),))
    assert stats.avg_bytes_by_column() == {"a": 8}
    assert stats.partition_count == 1
    assert stats.partition_column is None
