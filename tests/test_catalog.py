"""Tests for sql_parity_lab.catalog: the rule catalog is the source of truth."""

from __future__ import annotations

import dataclasses

import pytest

from sql_parity_lab.catalog import CATEGORIES, RULES, RULES_BY_ID, Rule, get_rule, rules_by_category


def test_catalog_has_28_documented_rules():
    assert len(RULES) == 28


def test_rule_ids_are_unique():
    ids = [r.id for r in RULES]
    assert len(ids) == len(set(ids))
    assert RULES_BY_ID.keys() == set(ids)


def test_every_category_has_at_least_one_rule():
    # README/PROGRESS claim all 10 categories are represented in the catalog.
    assert len(CATEGORIES) == 10
    for category in CATEGORIES:
        assert rules_by_category(category), f"category {category!r} has no rules"


def test_every_rule_belongs_to_a_known_category():
    for rule in RULES:
        assert rule.category in CATEGORIES


def test_every_rule_has_a_valid_severity():
    for rule in RULES:
        assert rule.severity in {"high", "medium", "low"}


def test_every_rule_has_nonempty_core_fields():
    for rule in RULES:
        assert rule.trap.strip()
        assert rule.athena_behavior.strip()
        assert rule.bigquery_behavior.strip()
        assert rule.example_sql.strip()


def test_tags_are_lowercase():
    # detect.py matches tags case-insensitively against a lowercased query,
    # so a tag that isn't already lowercase could never match.
    for rule in RULES:
        for tag in rule.tags:
            assert tag == tag.lower(), f"{rule.id} has a non-lowercase tag {tag!r}"


def test_get_rule_returns_the_matching_rule():
    rule = get_rule("R001")
    assert isinstance(rule, Rule)
    assert rule.id == "R001"
    assert "division" in rule.title.lower()


def test_get_rule_unknown_id_raises_keyerror_with_clear_message():
    with pytest.raises(KeyError, match="No such rule id: 'R999'"):
        get_rule("R999")


def test_get_rule_is_case_sensitive():
    # The catalog itself does no case normalization; the CLI does that
    # separately (rule_id.upper()) before calling get_rule.
    with pytest.raises(KeyError):
        get_rule("r001")


def test_rules_by_category_filters_correctly():
    arithmetic = rules_by_category("arithmetic")
    assert [r.id for r in arithmetic] == ["R001", "R002", "R003"]
    for rule in arithmetic:
        assert rule.category == "arithmetic"


def test_rules_by_category_preserves_catalog_order():
    distinct_groupby = rules_by_category("distinct_groupby")
    ids = [r.id for r in distinct_groupby]
    assert ids == sorted(ids)


def test_rules_by_category_unknown_category_returns_empty_tuple():
    assert rules_by_category("not_a_real_category") == ()


def test_rule_is_frozen():
    rule = RULES[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        rule.id = "R999"  # type: ignore[misc]
