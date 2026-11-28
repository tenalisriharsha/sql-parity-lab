"""Heuristically flag which catalog rules a given SQL query might trip over.

This is deliberately *not* a full semantic analyzer: it cannot know a
column's declared type, so it cannot prove that `a / b` really is integer
division. What it can do is notice the syntactic shapes that the rule
catalog documents as traps -- a bare `/`, an `ORDER BY` with no explicit
`NULLS FIRST`/`NULLS LAST`, a call to `APPROX_DISTINCT`, and so on -- and
point back at the catalog entry that explains why that shape is worth a
second look. Treat a match as "go read rule R0xx", not as a proof that the
query is broken.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from sql_parity_lab.catalog import RULES, Rule, get_rule
from sql_parity_lab.dialects import resolve_dialect

# Rules handled by a dedicated structural check instead of plain keyword
# matching on the raw SQL text (see the functions below).
_SPECIAL_RULE_IDS = frozenset({"R001", "R004", "R005"})

_ORDER_BY_CLAUSE_RE = re.compile(r"ORDER\s+BY\s+(.+?)(?:LIMIT\b|OFFSET\b|$)", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class RuleMatch:
    rule: Rule
    reason: str


def _detect_integer_division(sql: str, dialect: str) -> list[RuleMatch]:
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (ParseError, TokenError):
        return []
    if tree.find(exp.Div) is not None:
        return [
            RuleMatch(
                rule=get_rule("R001"),
                reason="Found a `/` division operator; confirm neither operand is an integer type before trusting the result across engines.",
            )
        ]
    return []


def _detect_null_ordering(sql: str) -> list[RuleMatch]:
    matches: list[RuleMatch] = []
    for clause in _ORDER_BY_CLAUSE_RE.findall(sql):
        for item in clause.split(","):
            item = item.strip()
            if not item or re.search(r"NULLS\s+(FIRST|LAST)", item, re.IGNORECASE):
                continue
            if re.search(r"\bDESC\b", item, re.IGNORECASE):
                matches.append(
                    RuleMatch(
                        rule=get_rule("R005"),
                        reason=f"`ORDER BY {item}` has no explicit NULLS clause; ASC/DESC default NULL position differs by engine.",
                    )
                )
            else:
                matches.append(
                    RuleMatch(
                        rule=get_rule("R004"),
                        reason=f"`ORDER BY {item}` has no explicit NULLS clause; ASC/DESC default NULL position differs by engine.",
                    )
                )
    return matches


def _detect_by_tags(sql: str) -> list[RuleMatch]:
    sql_lower = sql.lower()
    matches: list[RuleMatch] = []
    for rule in RULES:
        if rule.id in _SPECIAL_RULE_IDS or not rule.tags:
            continue
        for tag in rule.tags:
            if tag.lower() in sql_lower:
                matches.append(RuleMatch(rule=rule, reason=f"Found `{tag}` in the query text."))
                break
    return matches


def detect_rules(sql: str, engine: str = "athena") -> list[RuleMatch]:
    """Return every catalog rule whose trap pattern appears in ``sql``.

    ``engine`` selects which sqlglot dialect to parse with for the
    structural checks (currently only affects the integer-division check);
    it does not change the keyword-based checks, which are dialect-agnostic
    by design since the catalog documents cross-engine syntax.
    """
    dialect = resolve_dialect(engine)
    matches = [*_detect_integer_division(sql, dialect), *_detect_null_ordering(sql), *_detect_by_tags(sql)]
    # Stable de-dup by rule id while preserving first-seen order.
    seen: set[str] = set()
    deduped: list[RuleMatch] = []
    for match in matches:
        if match.rule.id in seen:
            continue
        seen.add(match.rule.id)
        deduped.append(match)
    return deduped
