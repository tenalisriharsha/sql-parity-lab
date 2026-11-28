"""Tests for sql_parity_lab.transpile: the sqlglot-based transpile wrapper.

These exercise the real sqlglot engine end to end (nothing in
sql_parity_lab is mocked) so a change in how sqlglot models the Athena or
BigQuery dialect would be caught here too.
"""

from __future__ import annotations

import pytest

from sql_parity_lab.dialects import UnsupportedEngineError
from sql_parity_lab.transpile import TranspileResult, transpile_sql


def test_transpile_athena_to_bigquery_rewrites_array_index():
    # README's headline example: arr[1] (1-based, Athena) -> arr[0] (0-based offset, BigQuery).
    result = transpile_sql("SELECT arr[1] FROM t", "athena", "bigquery", pretty=False)
    assert result.ok
    assert result.error is None
    assert "arr[0]" in result.transpiled_sql


def test_transpile_athena_to_bigquery_makes_null_ordering_explicit():
    result = transpile_sql("SELECT * FROM t ORDER BY a", "athena", "bigquery", pretty=False)
    assert result.ok
    assert "NULLS LAST" in result.transpiled_sql


def test_transpile_renames_regexp_like_to_regexp_contains():
    result = transpile_sql("SELECT REGEXP_LIKE(a, '^[0-9]+$') FROM t", "athena", "bigquery", pretty=False)
    assert result.ok
    assert "REGEXP_CONTAINS" in result.transpiled_sql


def test_transpile_result_carries_source_and_target_engine():
    result = transpile_sql("SELECT 1", "athena", "bigquery")
    assert result.source_engine == "athena"
    assert result.target_engine == "bigquery"
    assert result.source_sql == "SELECT 1"


def test_transpile_invalid_sql_is_reported_not_raised():
    result = transpile_sql("SELECT FROM FROM FROM", "athena", "bigquery")
    assert isinstance(result, TranspileResult)
    assert not result.ok
    assert result.transpiled_sql is None
    assert result.error is not None


def test_transpile_result_ok_property_matches_error_field():
    ok_result = TranspileResult(
        source_engine="athena", target_engine="bigquery", source_sql="SELECT 1", transpiled_sql="SELECT 1"
    )
    bad_result = TranspileResult(
        source_engine="athena", target_engine="bigquery", source_sql="(", transpiled_sql=None, error="boom"
    )
    assert ok_result.ok is True
    assert bad_result.ok is False


def test_transpile_unsupported_source_engine_raises():
    with pytest.raises(UnsupportedEngineError):
        transpile_sql("SELECT 1", "snowflake", "bigquery")


def test_transpile_unsupported_target_engine_raises():
    with pytest.raises(UnsupportedEngineError):
        transpile_sql("SELECT 1", "athena", "snowflake")


def test_transpile_same_engine_roundtrip_is_a_noop_parse():
    result = transpile_sql("SELECT a, b FROM t", "athena", "athena", pretty=False)
    assert result.ok
    assert result.transpiled_sql == "SELECT a, b FROM t"
