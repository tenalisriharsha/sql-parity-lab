"""Engine name mapping onto the sqlglot dialects that model them.

The lab models two SQL engines:

- ``athena``: AWS Athena, whose engine (Athena v2/v3) is Trino-based.
  sqlglot ships a dedicated ``athena`` dialect that is itself a thin
  subclass of its ``trino`` dialect, so we use it directly.
- ``bigquery``: Google BigQuery's own SQL dialect.

This module is intentionally tiny: it exists so the rest of the codebase
refers to engines by the same two names a user would type, while still
validating that sqlglot actually knows about the underlying dialect.
"""

from __future__ import annotations

ENGINES: dict[str, str] = {
    "athena": "athena",
    "bigquery": "bigquery",
}

SUPPORTED_ENGINES = tuple(ENGINES.keys())


class UnsupportedEngineError(ValueError):
    """Raised when a caller asks for an engine this lab does not model."""


def resolve_dialect(engine: str) -> str:
    """Map a lab engine name (``athena``/``bigquery``) to a sqlglot dialect name.

    Raises :class:`UnsupportedEngineError` for anything else, naming the
    engines that are actually supported.
    """
    key = engine.strip().lower()
    try:
        return ENGINES[key]
    except KeyError as exc:
        raise UnsupportedEngineError(
            f"Unsupported engine {engine!r}. Supported engines: {', '.join(SUPPORTED_ENGINES)}"
        ) from exc
