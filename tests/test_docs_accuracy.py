"""Regression test for issue #5.

README.md and the R013 catalog note (rendered into docs/RULE_CATALOG.md)
claim that sqlglot's athena->bigquery transpile rewrites `arr[1]` to
`arr[OFFSET(0)]`, and cite that transpile output as evidence for the
catalog entry. The actual transpile -- and the project's own
tests/test_transpile.py and tests/test_cli.py assertions -- show it
produces `arr[0]`. The docs' claim about what the transpile *outputs*
must match what the tool actually emits.
"""

from __future__ import annotations

import pathlib
import re

from sql_parity_lab.catalog import RULES
from sql_parity_lab.transpile import transpile_sql

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _actual_transpile_output() -> str:
    result = transpile_sql("SELECT arr[1] FROM t", "athena", "bigquery", pretty=False)
    assert result.ok
    assert result.error is None
    return result.transpiled_sql


def test_readme_array_index_claim_matches_actual_transpile_output():
    actual = _actual_transpile_output()
    assert "arr[0]" in actual

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    match = re.search(r"`arr\[1\]` on Athena is `(arr\[[^`]+\])` on BigQuery", readme)
    assert match, (
        "README no longer states the 'arr[1] on Athena is X on BigQuery' "
        "transpile claim; update this test if the wording changed"
    )
    claimed_output = match.group(1)
    assert claimed_output in actual, (
        f"README claims sqlglot's transpile output is {claimed_output!r}, "
        f"but it actually produces {actual!r}"
    )


def test_rule_catalog_r013_note_matches_actual_transpile_output():
    actual = _actual_transpile_output()

    r013 = next(rule for rule in RULES if rule.id == "R013")
    match = re.search(r"arr\[1\] <-> (arr\[.*?\])", r013.notes)
    assert match, (
        "R013's catalog note no longer cites the transpile round-trip; "
        "update this test if the wording changed"
    )
    claimed_output = match.group(1)
    assert claimed_output in actual, (
        f"R013's catalog note claims sqlglot's transpile output is "
        f"{claimed_output!r}, but it actually produces {actual!r}"
    )
