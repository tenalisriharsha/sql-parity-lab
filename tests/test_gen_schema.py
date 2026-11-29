"""Tests for sql_parity_lab.gen.schema: the typed-table schema shared by the
row generator and the DuckDB engine models.
"""

from __future__ import annotations

import pytest

from sql_parity_lab.gen.schema import ColumnSpec, ColumnType, TableSpec, parse_column_type, parse_schema


def test_parse_column_type_accepts_every_documented_type():
    assert parse_column_type("int") is ColumnType.INT
    assert parse_column_type("float") is ColumnType.FLOAT
    assert parse_column_type("string") is ColumnType.STRING
    assert parse_column_type("timestamp") is ColumnType.TIMESTAMP
    assert parse_column_type("array_int") is ColumnType.ARRAY_INT


def test_parse_column_type_is_case_and_whitespace_insensitive():
    assert parse_column_type(" INT ") is ColumnType.INT
    assert parse_column_type("Array_Int") is ColumnType.ARRAY_INT


def test_parse_column_type_unknown_type_raises_with_valid_choices_listed():
    with pytest.raises(ValueError) as exc_info:
        parse_column_type("decimal")
    message = str(exc_info.value)
    assert "decimal" in message
    assert "int" in message and "array_int" in message


def test_parse_schema_single_column():
    table = parse_schema("a:int")
    assert table.name == "t"
    assert table.columns == (ColumnSpec(name="a", type=ColumnType.INT),)
    assert table.column_names() == ("a",)


def test_parse_schema_multiple_columns_preserves_order():
    table = parse_schema("a:int,b:float,arr:array_int")
    assert table.column_names() == ("a", "b", "arr")
    assert [c.type for c in table.columns] == [ColumnType.INT, ColumnType.FLOAT, ColumnType.ARRAY_INT]


def test_parse_schema_strips_whitespace_around_entries_and_names():
    table = parse_schema(" a : int , b:float ")
    assert table.column_names() == ("a", "b")
    assert table.columns[0].type is ColumnType.INT


def test_parse_schema_skips_blank_entries_from_trailing_comma():
    table = parse_schema("a:int,")
    assert table.column_names() == ("a",)


def test_parse_schema_every_column_defaults_nullable_true():
    table = parse_schema("a:int,b:string")
    assert all(c.nullable for c in table.columns)


def test_parse_schema_empty_string_raises():
    with pytest.raises(ValueError, match="at least one column"):
        parse_schema("")


def test_parse_schema_missing_colon_raises():
    with pytest.raises(ValueError, match="Malformed schema entry"):
        parse_schema("a")


def test_parse_schema_empty_column_name_raises():
    with pytest.raises(ValueError, match="column name is empty"):
        parse_schema(":int")


def test_parse_schema_duplicate_column_name_raises():
    with pytest.raises(ValueError, match="Duplicate column name"):
        parse_schema("a:int,a:float")


def test_parse_schema_unknown_type_raises():
    with pytest.raises(ValueError, match="Unknown column type"):
        parse_schema("a:decimal")


def test_table_spec_column_names_matches_declared_order():
    table = TableSpec(
        name="t",
        columns=(
            ColumnSpec(name="z", type=ColumnType.STRING),
            ColumnSpec(name="y", type=ColumnType.INT),
        ),
    )
    assert table.column_names() == ("z", "y")
