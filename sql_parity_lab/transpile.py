"""Transpile a SQL query between Athena and BigQuery using sqlglot.

This module is a thin, typed wrapper around ``sqlglot.transpile``. It
exists to give the rest of the lab (and the CLI) a single place that
turns sqlglot's parse errors into a small, stable result type instead of
letting a raw sqlglot exception propagate.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot.errors import ParseError, TokenError

from sql_parity_lab.dialects import resolve_dialect


@dataclass(frozen=True)
class TranspileResult:
    source_engine: str
    target_engine: str
    source_sql: str
    transpiled_sql: str | None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def transpile_sql(sql: str, source_engine: str, target_engine: str, *, pretty: bool = True) -> TranspileResult:
    """Transpile ``sql`` from ``source_engine`` to ``target_engine``.

    ``source_engine``/``target_engine`` are lab engine names (``"athena"``
    or ``"bigquery"``), not raw sqlglot dialect names. Returns a
    :class:`TranspileResult`; parse/tokenize failures are captured in
    ``.error`` rather than raised, since a failing transpile is itself a
    useful, reportable finding (the two engines disagree on whether the
    query is even valid syntax).
    """
    source_dialect = resolve_dialect(source_engine)
    target_dialect = resolve_dialect(target_engine)

    try:
        statements = sqlglot.transpile(sql, read=source_dialect, write=target_dialect, pretty=pretty)
    except (ParseError, TokenError) as exc:
        return TranspileResult(
            source_engine=source_engine,
            target_engine=target_engine,
            source_sql=sql,
            transpiled_sql=None,
            error=str(exc),
        )

    return TranspileResult(
        source_engine=source_engine,
        target_engine=target_engine,
        source_sql=sql,
        transpiled_sql=";\n".join(statements),
    )
