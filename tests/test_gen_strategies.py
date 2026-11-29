"""Tests for sql_parity_lab.gen.strategies: Hypothesis-based row generation.

These run the real Hypothesis strategies (nothing mocked) since the whole
point under test is that the documented edge cases and determinism
guarantees hold for actual generated data.
"""

from __future__ import annotations

import datetime as dt

import pytest

from sql_parity_lab.gen.schema import ColumnSpec, ColumnType, TableSpec
from sql_parity_lab.gen.strategies import generate_rows

_ALL_TYPES_TABLE = TableSpec(
    name="t",
    columns=(
        ColumnSpec(name="i", type=ColumnType.INT),
        ColumnSpec(name="f", type=ColumnType.FLOAT),
        ColumnSpec(name="s", type=ColumnType.STRING),
        ColumnSpec(name="ts", type=ColumnType.TIMESTAMP),
        ColumnSpec(name="arr", type=ColumnType.ARRAY_INT),
    ),
)


def test_generate_rows_returns_exactly_n_rows():
    rows = generate_rows(_ALL_TYPES_TABLE, 10, seed=0)
    assert len(rows) == 10


def test_generate_rows_each_row_has_every_column_key():
    rows = generate_rows(_ALL_TYPES_TABLE, 5, seed=0)
    for row in rows:
        assert set(row.keys()) == {"i", "f", "s", "ts", "arr"}


def test_generate_rows_is_deterministic_for_same_seed():
    first = generate_rows(_ALL_TYPES_TABLE, 20, seed=42)
    second = generate_rows(_ALL_TYPES_TABLE, 20, seed=42)
    assert first == second


def test_generate_rows_different_seeds_produce_different_data():
    first = generate_rows(_ALL_TYPES_TABLE, 20, seed=1)
    second = generate_rows(_ALL_TYPES_TABLE, 20, seed=2)
    assert first != second


def test_generate_rows_rejects_zero_rows():
    with pytest.raises(ValueError, match="n_rows must be >= 1"):
        generate_rows(_ALL_TYPES_TABLE, 0)


def test_generate_rows_rejects_negative_rows():
    with pytest.raises(ValueError, match="n_rows must be >= 1"):
        generate_rows(_ALL_TYPES_TABLE, -5)


def test_generate_rows_single_row_is_allowed():
    rows = generate_rows(_ALL_TYPES_TABLE, 1, seed=0)
    assert len(rows) == 1


def test_generate_rows_int_column_values_are_ints_or_none():
    table = TableSpec(name="t", columns=(ColumnSpec(name="i", type=ColumnType.INT),))
    rows = generate_rows(table, 200, seed=0)
    for row in rows:
        assert row["i"] is None or isinstance(row["i"], int)


def test_generate_rows_float_column_values_are_floats_or_none_and_finite():
    table = TableSpec(name="t", columns=(ColumnSpec(name="f", type=ColumnType.FLOAT),))
    rows = generate_rows(table, 200, seed=0)
    for row in rows:
        value = row["f"]
        assert value is None or (isinstance(value, float) and value == value and abs(value) != float("inf"))


def test_generate_rows_string_column_values_are_strings_or_none():
    table = TableSpec(name="t", columns=(ColumnSpec(name="s", type=ColumnType.STRING),))
    rows = generate_rows(table, 200, seed=0)
    for row in rows:
        assert row["s"] is None or isinstance(row["s"], str)


def test_generate_rows_timestamp_column_values_are_datetimes_or_none():
    table = TableSpec(name="t", columns=(ColumnSpec(name="ts", type=ColumnType.TIMESTAMP),))
    rows = generate_rows(table, 200, seed=0)
    for row in rows:
        assert row["ts"] is None or isinstance(row["ts"], dt.datetime)


def test_generate_rows_array_int_column_values_are_lists_of_ints_or_none():
    table = TableSpec(name="t", columns=(ColumnSpec(name="arr", type=ColumnType.ARRAY_INT),))
    rows = generate_rows(table, 200, seed=0)
    for row in rows:
        value = row["arr"]
        if value is None:
            continue
        assert isinstance(value, list)
        assert all(isinstance(v, int) for v in value)


def test_generate_rows_hits_documented_int_edge_cases_over_enough_rows():
    table = TableSpec(name="t", columns=(ColumnSpec(name="i", type=ColumnType.INT, nullable=False),))
    rows = generate_rows(table, 500, seed=0)
    values = {row["i"] for row in rows}
    # README/docstring-promised edge cases: 0, 1, -1, INT32_MAX, INT32_MIN.
    assert {0, 1, -1, 2**31 - 1, -(2**31)} & values


def test_generate_rows_hits_documented_float_edge_cases_over_enough_rows():
    table = TableSpec(name="t", columns=(ColumnSpec(name="f", type=ColumnType.FLOAT, nullable=False),))
    rows = generate_rows(table, 500, seed=0)
    values = {row["f"] for row in rows}
    assert {0.0, 1.5, -1.5, 2.5, -2.5} & values


def test_generate_rows_hits_empty_array_edge_case_over_enough_rows():
    table = TableSpec(name="t", columns=(ColumnSpec(name="arr", type=ColumnType.ARRAY_INT, nullable=False),))
    rows = generate_rows(table, 500, seed=0)
    assert any(row["arr"] == [] for row in rows)


def test_generate_rows_hits_empty_string_edge_case_over_enough_rows():
    table = TableSpec(name="t", columns=(ColumnSpec(name="s", type=ColumnType.STRING, nullable=False),))
    rows = generate_rows(table, 500, seed=0)
    assert any(row["s"] == "" for row in rows)


def test_generate_rows_non_nullable_column_never_yields_none():
    table = TableSpec(name="t", columns=(ColumnSpec(name="i", type=ColumnType.INT, nullable=False),))
    rows = generate_rows(table, 500, seed=0)
    assert all(row["i"] is not None for row in rows)


def test_generate_rows_nullable_column_can_yield_none_over_enough_rows():
    table = TableSpec(name="t", columns=(ColumnSpec(name="i", type=ColumnType.INT, nullable=True),))
    rows = generate_rows(table, 500, seed=0)
    assert any(row["i"] is None for row in rows)
