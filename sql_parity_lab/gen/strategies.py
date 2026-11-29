"""Hypothesis-based row generation for the differential engine models.

Each column type gets a strategy that deliberately mixes in the edge-case
values the rule catalog calls out -- NULL, zero, negative numbers, boundary
timestamps, empty arrays -- alongside ordinary randomized values, rather
than leaving them to chance.

``generate_rows`` is deterministic for a given ``(table, n_rows, seed)``:
it runs a Hypothesis ``@given``-decorated function exactly ``n_rows`` times
under a fixed Hypothesis seed, appending one row per call. This is a
standard way to use Hypothesis as a seeded data generator outside of a
test assertion -- the decorated function always runs exactly
``max_examples`` times here since it never fails, so there is nothing for
Hypothesis to shrink.
"""

from __future__ import annotations

import datetime as dt

from hypothesis import given, seed as hypothesis_seed, settings
from hypothesis import strategies as st

from sql_parity_lab.gen.schema import ColumnSpec, ColumnType, TableSpec

_INT_EDGE_CASES: tuple[int, ...] = (0, 1, -1, 2**31 - 1, -(2**31))
_FLOAT_EDGE_CASES: tuple[float, ...] = (0.0, -0.0, 1.5, -1.5, 2.5, -2.5)
_TIMESTAMP_EDGE_CASES: tuple[dt.datetime, ...] = (
    dt.datetime(1970, 1, 1, 0, 0, 0),
    dt.datetime(2038, 1, 19, 3, 14, 7),
    dt.datetime(1999, 12, 31, 23, 59, 59),
)


def _int_strategy() -> st.SearchStrategy[int]:
    return st.one_of(
        st.sampled_from(_INT_EDGE_CASES),
        st.integers(min_value=-1_000_000, max_value=1_000_000),
    )


def _float_strategy() -> st.SearchStrategy[float]:
    return st.one_of(
        st.sampled_from(_FLOAT_EDGE_CASES),
        st.floats(min_value=-1_000.0, max_value=1_000.0, allow_nan=False, allow_infinity=False),
    )


def _string_strategy() -> st.SearchStrategy[str]:
    return st.one_of(
        st.just(""),
        st.text(
            alphabet=st.characters(min_codepoint=32, max_codepoint=126),
            min_size=1,
            max_size=12,
        ),
    )


def _timestamp_strategy() -> st.SearchStrategy[dt.datetime]:
    return st.one_of(
        st.sampled_from(_TIMESTAMP_EDGE_CASES),
        st.datetimes(min_value=dt.datetime(2000, 1, 1), max_value=dt.datetime(2030, 1, 1)),
    )


def _array_int_strategy() -> st.SearchStrategy[list[int]]:
    return st.one_of(
        st.just([]),
        st.lists(_int_strategy(), min_size=1, max_size=5),
    )


_STRATEGY_BY_TYPE = {
    ColumnType.INT: _int_strategy,
    ColumnType.FLOAT: _float_strategy,
    ColumnType.STRING: _string_strategy,
    ColumnType.TIMESTAMP: _timestamp_strategy,
    ColumnType.ARRAY_INT: _array_int_strategy,
}


def _column_strategy(column: ColumnSpec) -> st.SearchStrategy[object]:
    base = _STRATEGY_BY_TYPE[column.type]()
    if column.nullable:
        return st.one_of(st.none(), base)
    return base


def generate_rows(table: TableSpec, n_rows: int, seed: int = 0) -> list[dict[str, object]]:
    """Generate ``n_rows`` rows for ``table``, deterministic for a given seed.

    Raises :class:`ValueError` if ``n_rows`` is less than 1.
    """
    if n_rows < 1:
        raise ValueError("n_rows must be >= 1")

    names = table.column_names()
    strategy = st.tuples(*[_column_strategy(c) for c in table.columns])
    rows: list[dict[str, object]] = []

    @hypothesis_seed(seed)
    @settings(max_examples=n_rows, database=None, deadline=None)
    @given(strategy)
    def _collect(values: tuple[object, ...]) -> None:
        rows.append(dict(zip(names, values, strict=True)))

    _collect()
    return rows
