"""Tests for sql_parity_lab.dialects: lab engine name -> sqlglot dialect mapping."""

from __future__ import annotations

import pytest

from sql_parity_lab.dialects import SUPPORTED_ENGINES, UnsupportedEngineError, resolve_dialect


def test_supported_engines_are_athena_and_bigquery():
    assert set(SUPPORTED_ENGINES) == {"athena", "bigquery"}


def test_resolve_dialect_athena():
    assert resolve_dialect("athena") == "athena"


def test_resolve_dialect_bigquery():
    assert resolve_dialect("bigquery") == "bigquery"


def test_resolve_dialect_normalizes_case_and_whitespace():
    assert resolve_dialect(" ATHENA ") == "athena"
    assert resolve_dialect("BigQuery") == "bigquery"


def test_resolve_dialect_unsupported_engine_raises():
    with pytest.raises(UnsupportedEngineError):
        resolve_dialect("snowflake")


def test_resolve_dialect_error_message_lists_supported_engines():
    with pytest.raises(UnsupportedEngineError, match="athena") as excinfo:
        resolve_dialect("redshift")
    assert "bigquery" in str(excinfo.value)
    assert "redshift" in str(excinfo.value)


def test_unsupported_engine_error_is_a_value_error():
    assert issubclass(UnsupportedEngineError, ValueError)
