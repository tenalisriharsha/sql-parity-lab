"""Tiny typed-table schema shared by the row generator and the DuckDB engine models.

This is deliberately not a general-purpose schema system: it covers just
the five column types the rule catalog's arithmetic and null-handling
rules need (see ``docs/ENGINE_MODELS.md``).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ColumnType(str, Enum):
    """A column type the row generator and the DuckDB engine models both understand."""

    INT = "int"
    FLOAT = "float"
    STRING = "string"
    TIMESTAMP = "timestamp"
    ARRAY_INT = "array_int"


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    type: ColumnType
    nullable: bool = True


@dataclass(frozen=True)
class TableSpec:
    name: str
    columns: tuple[ColumnSpec, ...]

    def column_names(self) -> tuple[str, ...]:
        return tuple(c.name for c in self.columns)


def parse_column_type(value: str) -> ColumnType:
    """Parse a user-facing type name (e.g. from the CLI) into a :class:`ColumnType`.

    Raises :class:`ValueError` naming the valid choices if ``value`` isn't one.
    """
    key = value.strip().lower()
    try:
        return ColumnType(key)
    except ValueError as exc:
        valid = ", ".join(t.value for t in ColumnType)
        raise ValueError(f"Unknown column type {value!r}. Valid types: {valid}") from exc


def parse_schema(spec: str) -> TableSpec:
    """Parse a CLI-friendly schema string like ``"a:int,b:int,arr:array_int"``.

    Column order is preserved from the input string. Raises :class:`ValueError`
    with a clear message on a malformed entry, an unknown type, or a duplicate
    column name.
    """
    columns: list[ColumnSpec] = []
    seen: set[str] = set()
    for raw_entry in spec.split(","):
        entry = raw_entry.strip()
        if not entry:
            continue
        if ":" not in entry:
            raise ValueError(f"Malformed schema entry {entry!r}; expected 'name:type'.")
        name, _, type_name = entry.partition(":")
        name = name.strip()
        if not name:
            raise ValueError(f"Malformed schema entry {entry!r}; column name is empty.")
        if name in seen:
            raise ValueError(f"Duplicate column name {name!r} in schema.")
        seen.add(name)
        columns.append(ColumnSpec(name=name, type=parse_column_type(type_name)))
    if not columns:
        raise ValueError("Schema must declare at least one column.")
    return TableSpec(name="t", columns=tuple(columns))
