"""Tests for sql_parity_lab.detect: the heuristic rule-matching detector.

These run the real detector against real SQL text (no mocking of
sql_parity_lab.catalog or sqlglot) since the detector's whole job is to
notice syntactic shapes in a raw query string.
"""

from __future__ import annotations

import pytest

from sql_parity_lab.detect import RuleMatch, detect_rules
from sql_parity_lab.dialects import UnsupportedEngineError


def _ids(matches: list[RuleMatch]) -> set[str]:
    return {m.rule.id for m in matches}


def test_detects_integer_division():
    matches = detect_rules("SELECT a / b FROM t")
    assert "R001" in _ids(matches)


def test_detects_order_by_asc_missing_nulls_clause():
    matches = detect_rules("SELECT * FROM t ORDER BY a")
    ids = _ids(matches)
    assert "R004" in ids
    assert "R005" not in ids


def test_detects_order_by_desc_missing_nulls_clause():
    matches = detect_rules("SELECT * FROM t ORDER BY a DESC")
    ids = _ids(matches)
    assert "R005" in ids
    assert "R004" not in ids


def test_explicit_nulls_clause_is_not_flagged():
    matches = detect_rules("SELECT * FROM t ORDER BY a NULLS LAST")
    ids = _ids(matches)
    assert "R004" not in ids
    assert "R005" not in ids


def test_detects_array_indexing_by_tag():
    matches = detect_rules("SELECT arr[1] FROM t")
    assert "R013" in _ids(matches)


def test_detects_try_cast_null_safe_cast_rule():
    matches = detect_rules("SELECT TRY_CAST(a AS INTEGER) FROM t")
    assert "R025" in _ids(matches)


def test_detects_approx_distinct():
    matches = detect_rules("SELECT APPROX_DISTINCT(a) FROM t")
    assert "R018" in _ids(matches)


def test_clean_query_has_no_matches():
    matches = detect_rules("SELECT a, b FROM t WHERE a = 1")
    assert matches == []


def test_headline_example_from_readme_matches_three_rules():
    # README's own worked example for `check`.
    matches = detect_rules("SELECT a / b, arr[1] FROM t ORDER BY a")
    ids = _ids(matches)
    assert ids == {"R001", "R004", "R013"}


def test_matches_are_deduplicated_by_rule_id():
    matches = detect_rules("SELECT a / b, c / d, e / f FROM t")
    ids = [m.rule.id for m in matches]
    assert ids.count("R001") == 1


def test_matches_preserve_first_seen_order():
    matches = detect_rules("SELECT a / b, arr[1] FROM t ORDER BY a")
    ids = [m.rule.id for m in matches]
    # Integer division check runs before NULL-ordering before tag matching.
    assert ids.index("R001") < ids.index("R004") < ids.index("R013")


def test_unparseable_sql_does_not_raise_and_skips_structural_checks():
    matches = detect_rules("not valid $$$ sql at all")
    assert matches == []


def test_each_match_has_a_nonempty_reason():
    matches = detect_rules("SELECT a / b FROM t ORDER BY a")
    for match in matches:
        assert isinstance(match, RuleMatch)
        assert match.reason.strip()


def test_detect_rules_respects_engine_dialect_for_structural_checks():
    # The integer-division structural check parses with the requested
    # engine's dialect; it should still find `/` when parsed as bigquery.
    matches = detect_rules("SELECT a / b FROM t", engine="bigquery")
    assert "R001" in _ids(matches)


def test_detect_rules_unsupported_engine_raises():
    with pytest.raises(UnsupportedEngineError):
        detect_rules("SELECT 1", engine="snowflake")


def test_default_engine_is_athena():
    # Calling without an engine argument should behave like engine="athena".
    assert _ids(detect_rules("SELECT a / b FROM t")) == _ids(detect_rules("SELECT a / b FROM t", engine="athena"))
