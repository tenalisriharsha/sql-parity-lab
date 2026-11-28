"""The rule catalog: documented semantic differences between Athena (Trino) and BigQuery.

Every entry here is a *documented* behavioral difference taken from each
engine's own reference docs, not a result observed by running a real
Athena or BigQuery query. See ``docs/RULE_CATALOG.md`` (generated from this
module by ``scripts/generate_rule_catalog.py``) for the human-readable
version, and the project README for how this fits into the rest of the lab.

Each :class:`Rule` carries ``tags``: lowercase substrings that
``sql_parity_lab.detect`` looks for (case-insensitively) in a raw SQL
string as part of its heuristic detector for that rule. Tags are a cheap
signal, not a parser -- see ``detect.py`` for the few rules that get a
real sqlglot AST check instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    category: str
    severity: str  # "high" | "medium" | "low"
    trap: str
    athena_behavior: str
    bigquery_behavior: str
    example_sql: str
    tags: tuple[str, ...] = field(default_factory=tuple)
    notes: str = ""


CATEGORIES: tuple[str, ...] = (
    "arithmetic",
    "null_handling",
    "timestamp_timezone",
    "date_parsing_formatting",
    "string_case",
    "array_indexing",
    "regex_dialects",
    "approx_functions",
    "distinct_groupby",
    "type_coercion",
)

RULES: tuple[Rule, ...] = (
    Rule(
        id="R001",
        title="Integer division truncates on Athena, always floats on BigQuery",
        category="arithmetic",
        severity="high",
        trap="The same `a / b` over two integer columns returns a different type and value.",
        athena_behavior=(
            "Trino's `/` on two integer operands performs integer division, truncating "
            "toward zero. `7 / 2` is `3`; `-7 / 2` is `-3`."
        ),
        bigquery_behavior=(
            "BigQuery's `/` always performs floating-point division regardless of operand "
            "types and returns FLOAT64. `7 / 2` is `3.5`."
        ),
        example_sql="SELECT a / b FROM t",
        tags=("/",),
        notes="sqlglot's transpile does not rewrite `/` because the syntax is identical; the trap only shows up at execution time.",
    ),
    Rule(
        id="R002",
        title="Division by zero: error vs. IEEE-754 infinity",
        category="arithmetic",
        severity="high",
        trap="A float division by zero silently returns Infinity on one engine and raises an error on the other.",
        athena_behavior=(
            "Trino raises an error for integer division by zero, but DOUBLE division by "
            "zero follows IEEE-754 and returns Infinity/NaN rather than erroring."
        ),
        bigquery_behavior=(
            "BigQuery raises an error for division by zero for any numeric type, integer "
            "or float. Use `SAFE_DIVIDE(a, b)` to get NULL instead of an error."
        ),
        example_sql="SELECT a / 0.0 FROM t",
        tags=("safe_divide", "/ 0"),
    ),
    Rule(
        id="R003",
        title="CAST of a fractional number to an integer truncates vs. rounds",
        category="arithmetic",
        severity="high",
        trap="`CAST(1.5 AS <int type>)` returns 1 on one engine and 2 on the other.",
        athena_behavior=(
            "Trino's `CAST(DOUBLE AS INTEGER)` truncates the fractional part (rounds "
            "toward zero), matching a C-style numeric narrowing cast."
        ),
        bigquery_behavior=(
            "BigQuery's `CAST(FLOAT64 AS INT64)` rounds to the nearest integer, with ties "
            "rounding away from zero, and raises an error if the value is out of range."
        ),
        example_sql="SELECT CAST(a AS INTEGER) FROM t",
        tags=("cast(", "as integer", "as int64", "as bigint"),
    ),
    Rule(
        id="R004",
        title="ORDER BY ASC default NULL position differs",
        category="null_handling",
        severity="high",
        trap="`ORDER BY a` with no explicit NULLS clause sorts NULLs to opposite ends.",
        athena_behavior="Trino's default for `ORDER BY ... ASC` is `NULLS LAST`: NULLs sort after every non-NULL value.",
        bigquery_behavior="BigQuery's default for `ORDER BY ... ASC` is `NULLS FIRST`: NULLs sort before every non-NULL value.",
        example_sql="SELECT * FROM t ORDER BY a",
        tags=("order by",),
        notes="sqlglot's own athena->bigquery transpile makes this explicit by inserting `NULLS LAST`, which is how this difference was confirmed for this catalog.",
    ),
    Rule(
        id="R005",
        title="ORDER BY DESC default NULL position differs",
        category="null_handling",
        severity="high",
        trap="`ORDER BY a DESC` with no explicit NULLS clause sorts NULLs to opposite ends.",
        athena_behavior="Trino's default for `ORDER BY ... DESC` is `NULLS FIRST`.",
        bigquery_behavior="BigQuery's default for `ORDER BY ... DESC` is `NULLS LAST`.",
        example_sql="SELECT * FROM t ORDER BY a DESC",
        tags=("order by",),
    ),
    Rule(
        id="R006",
        title="TIMESTAMP is timezone-naive on Athena, an absolute UTC instant on BigQuery",
        category="timestamp_timezone",
        severity="high",
        trap="A column called TIMESTAMP means two different data models, not just a formatting difference.",
        athena_behavior=(
            "Athena's plain `TIMESTAMP` type (inherited from Hive/Glue tables) stores a "
            "naive wall-clock value with no attached time zone. `TIMESTAMP WITH TIME ZONE` "
            "is a separate, explicit type."
        ),
        bigquery_behavior=(
            "BigQuery's `TIMESTAMP` type is always an absolute point in time (an instant), "
            "internally tracked in UTC. The naive, zone-less equivalent of Athena's "
            "`TIMESTAMP` is BigQuery's `DATETIME` type, not BigQuery's `TIMESTAMP`."
        ),
        example_sql="SELECT CAST(a AS TIMESTAMP) FROM t",
        tags=("timestamp",),
    ),
    Rule(
        id="R007",
        title="CURRENT_TIMESTAMP default time zone differs",
        category="timestamp_timezone",
        severity="medium",
        trap="`CURRENT_TIMESTAMP` returns a value tagged with the session zone on one engine and is always UTC on the other.",
        athena_behavior=(
            "Trino's `CURRENT_TIMESTAMP` returns a `TIMESTAMP WITH TIME ZONE` carrying the "
            "session's configured time zone (which defaults to the client/driver zone, not "
            "necessarily UTC)."
        ),
        bigquery_behavior=(
            "BigQuery's `CURRENT_TIMESTAMP()` always returns an absolute UTC instant; "
            "rendering it in another zone requires `FORMAT_TIMESTAMP(fmt, ts, zone)`."
        ),
        example_sql="SELECT CURRENT_TIMESTAMP FROM t",
        tags=("current_timestamp",),
    ),
    Rule(
        id="R008",
        title="Timestamp string literal parsing assumes different default zones",
        category="timestamp_timezone",
        severity="medium",
        trap="The same unqualified timestamp string literal is anchored to a different zone by each engine.",
        athena_behavior=(
            "A Trino `TIMESTAMP` literal without an offset ('2024-01-01 00:00:00') is "
            "parsed as a naive wall-clock value with no zone attached."
        ),
        bigquery_behavior=(
            "BigQuery parses an unqualified TIMESTAMP string literal as UTC by default "
            "unless a zone or offset is present in the string itself."
        ),
        example_sql="SELECT TIMESTAMP '2024-01-01 00:00:00' FROM t",
        tags=("timestamp '",),
    ),
    Rule(
        id="R009",
        title="Date/time format token dialect differs (Java patterns vs. strftime)",
        category="date_parsing_formatting",
        severity="high",
        trap="Copying a format string between engines parses silently wrong or raises an error.",
        athena_behavior=(
            "Trino's `date_parse`/`format_datetime` use Java `DateTimeFormatter`-style "
            "patterns, e.g. `'yyyy-MM-dd HH:mm:ss'`."
        ),
        bigquery_behavior=(
            "BigQuery's `PARSE_TIMESTAMP`/`FORMAT_TIMESTAMP` use strftime-style tokens, "
            "e.g. `'%Y-%m-%d %H:%M:%S'`. `'yyyy-MM-dd'` is not a valid BigQuery format string."
        ),
        example_sql="SELECT date_parse(a, '%Y-%m-%d') FROM t",
        tags=("date_parse", "format_datetime", "parse_timestamp", "format_timestamp"),
    ),
    Rule(
        id="R010",
        title="Implicit string-to-date/timestamp cast accepts different literal shapes",
        category="date_parsing_formatting",
        severity="medium",
        trap="A string literal that casts cleanly on one engine raises a parse error on the other.",
        athena_behavior=(
            "Trino's implicit CAST of a string to DATE/TIMESTAMP requires the literal to "
            "match the strict ISO-8601 TIMESTAMP literal grammar (date, single space, time)."
        ),
        bigquery_behavior=(
            "BigQuery's implicit CAST accepts a wider range of ISO-8601 variants: a date-only "
            "string, 'T' or space as the date/time separator, and an optional UTC offset suffix."
        ),
        example_sql="SELECT CAST(a AS TIMESTAMP) FROM t",
        tags=("as timestamp", "as date"),
    ),
    Rule(
        id="R011",
        title="Unquoted identifier case folding differs",
        category="string_case",
        severity="medium",
        trap="The same unquoted table/column name resolves differently depending on how it was created.",
        athena_behavior=(
            "Athena/Trino fold unquoted identifiers to lowercase (ANSI SQL default) and "
            "match case-insensitively; only double-quoted identifiers preserve case."
        ),
        bigquery_behavior=(
            "BigQuery dataset and table identifiers are case-sensitive exactly as written "
            "(no folding), while unquoted column name resolution is case-insensitive but "
            "the declared case is preserved in output."
        ),
        example_sql="SELECT MyColumn FROM MyDataset.MyTable",
        tags=(),
    ),
    Rule(
        id="R012",
        title="COLLATE is BigQuery-only syntax",
        category="string_case",
        severity="low",
        trap="A query using COLLATE for case-insensitive comparison is valid on one engine and a syntax error on the other.",
        athena_behavior="Trino/Athena has no `COLLATE` clause; string comparisons always use byte/code-point order and are always case-sensitive unless you wrap both sides in `lower()`/`upper()`.",
        bigquery_behavior="BigQuery supports `COLLATE 'und:ci'` (and other named collations) on STRING columns/literals for case-insensitive or locale-aware comparison.",
        example_sql="SELECT * FROM t WHERE a = b COLLATE 'und:ci'",
        tags=("collate",),
    ),
    Rule(
        id="R013",
        title="Array indexing is 1-based on Athena, 0-based on BigQuery",
        category="array_indexing",
        severity="high",
        trap="The classic off-by-one: `arr[1]` means the first element on one engine and the second on the other.",
        athena_behavior="Trino's `arr[n]` subscript is 1-based: `arr[1]` is the first element.",
        bigquery_behavior="BigQuery's array access requires `arr[OFFSET(n)]` (0-based) or `arr[ORDINAL(n)]` (1-based, for parity with other SQL dialects); the bare `arr[n]` offset form used by Trino is 0-based under the hood.",
        example_sql="SELECT arr[1] FROM t",
        tags=("[1]", "[0]", "offset(", "ordinal("),
        notes="sqlglot's own athena<->bigquery transpile already rewrites the index (arr[1] <-> arr[OFFSET(0)]), confirming this mapping for the catalog.",
    ),
    Rule(
        id="R014",
        title="Out-of-bounds array access: NULL vs. error",
        category="array_indexing",
        severity="medium",
        trap="Reading past the end of an array is silently NULL on one engine and a thrown error on the other.",
        athena_behavior="Trino's `arr[n]` (and `element_at`) returns NULL for an index outside the array's bounds instead of raising an error.",
        bigquery_behavior="BigQuery's `arr[OFFSET(n)]`/`arr[ORDINAL(n)]` raise an error for an out-of-range index; use `SAFE_OFFSET(n)`/`SAFE_ORDINAL(n)` to get NULL instead.",
        example_sql="SELECT arr[OFFSET(10)] FROM t",
        tags=("safe_offset", "safe_ordinal"),
    ),
    Rule(
        id="R015",
        title="Regex predicate function name differs",
        category="regex_dialects",
        severity="low",
        trap="A regex predicate that parses on one engine is an unknown-function error on the other.",
        athena_behavior="Trino/Athena exposes `REGEXP_LIKE(value, pattern)`.",
        bigquery_behavior="BigQuery exposes the equivalent as `REGEXP_CONTAINS(value, pattern)`.",
        example_sql="SELECT REGEXP_LIKE(a, '^[0-9]+$') FROM t",
        tags=("regexp_like", "regexp_contains"),
        notes="sqlglot already renames this automatically on transpile.",
    ),
    Rule(
        id="R016",
        title="Regex engine and string-literal escaping differ",
        category="regex_dialects",
        severity="medium",
        trap="A pattern with backslash escapes that works on one engine double-escapes or fails on the other.",
        athena_behavior="Trino's regexp functions are backed by RE2J (a Java port of RE2); pattern strings are ordinary SQL string literals, so a literal backslash must be written `\\\\` inside the SQL string.",
        bigquery_behavior="BigQuery's `REGEXP_*` functions are backed by RE2 directly, and BigQuery additionally supports raw string literals (`r'...'`) which treat backslashes literally -- a pattern written assuming raw-string semantics breaks if pasted into a normal string literal (or onto Trino).",
        example_sql="SELECT REGEXP_EXTRACT(a, r'(\\d+)') FROM t",
        tags=("regexp_extract", "regexp_replace", "r'"),
    ),
    Rule(
        id="R017",
        title="REGEXP_EXTRACT group-index defaults differ",
        category="regex_dialects",
        severity="medium",
        trap="Omitting the capture-group argument returns a different substring on each engine.",
        athena_behavior="Trino's `regexp_extract(string, pattern, group)` defaults the group argument to `0` (the whole match) when omitted, and returns NULL if the requested group index doesn't exist in the pattern.",
        bigquery_behavior="BigQuery's `REGEXP_EXTRACT(value, regex)` returns the first capturing group's match if the pattern has exactly one, or the whole match if it has none; a pattern with more than one capturing group is a runtime error.",
        example_sql="SELECT REGEXP_EXTRACT(a, '([0-9]+)-([0-9]+)') FROM t",
        tags=("regexp_extract",),
    ),
    Rule(
        id="R018",
        title="Approximate distinct-count function name and error bound differ",
        category="approx_functions",
        severity="medium",
        trap="An approximate COUNT(DISTINCT) substitute returns a slightly different number on each engine for identical data, by design.",
        athena_behavior="Trino/Athena's `APPROX_DISTINCT(x)` uses a HyperLogLog sketch with a default standard error of about 2.3%, configurable via a second argument.",
        bigquery_behavior="BigQuery's `APPROX_COUNT_DISTINCT(x)` also uses an HLL++ sketch internally but with its own fixed precision/error characteristics; the two are not expected to return identical counts for the same input.",
        example_sql="SELECT APPROX_DISTINCT(a) FROM t",
        tags=("approx_distinct", "approx_count_distinct"),
        notes="sqlglot already renames the function name automatically on transpile; the error-bound difference remains regardless.",
    ),
    Rule(
        id="R019",
        title="Approximate percentile/quantile function signatures differ",
        category="approx_functions",
        severity="medium",
        trap="The call shape itself differs, not just the name: one takes a 0-1 percentile, the other a count of boundaries.",
        athena_behavior="Trino/Athena's `APPROX_PERCENTILE(x, p)` takes a target percentile `p` in `[0, 1]` and returns one value.",
        bigquery_behavior="BigQuery's `APPROX_QUANTILES(x, n)` takes a number of quantile boundaries `n` and returns an array of `n + 1` values spanning the distribution.",
        example_sql="SELECT APPROX_PERCENTILE(a, 0.5) FROM t",
        tags=("approx_percentile", "approx_quantiles"),
    ),
    Rule(
        id="R020",
        title="HyperLogLog sketches are not binary-portable across engines",
        category="approx_functions",
        severity="low",
        trap="A serialized HLL sketch computed on one engine cannot be merged with or read by the other.",
        athena_behavior="Trino/Athena's `approx_set()` produces an engine-specific HyperLogLog sketch blob (`HyperLogLog` type).",
        bigquery_behavior="BigQuery's `HLL_COUNT.INIT()` produces its own sketch blob (`BYTES`) format. The two sketch formats are incompatible: you cannot `HLL_COUNT.MERGE` a Trino sketch, or vice versa.",
        example_sql="SELECT approx_set(a) FROM t",
        tags=("approx_set", "hll_count"),
    ),
    Rule(
        id="R021",
        title="SELECT DISTINCT restricts what ORDER BY may reference on BigQuery only",
        category="distinct_groupby",
        severity="medium",
        trap="Adding DISTINCT to a query makes a previously valid ORDER BY clause a syntax error -- but only on one engine.",
        athena_behavior="Trino/Athena allows `ORDER BY` after `SELECT DISTINCT` to reference any expression over the underlying tables, even if it is not in the SELECT list.",
        bigquery_behavior="BigQuery requires that, when `SELECT DISTINCT` is used, `ORDER BY` may only reference column names or aliases that appear in the SELECT list.",
        example_sql="SELECT DISTINCT a FROM t ORDER BY b",
        tags=("select distinct",),
    ),
    Rule(
        id="R022",
        title="GROUP BY ALL shorthand is BigQuery-only",
        category="distinct_groupby",
        severity="low",
        trap="A query relying on automatic grouping parses on one engine and is a syntax error on the other.",
        athena_behavior="Trino/Athena has no automatic grouping shorthand: every non-aggregated SELECT expression must be listed explicitly (or by ordinal position) in `GROUP BY`.",
        bigquery_behavior="BigQuery supports `GROUP BY ALL`, which automatically groups by every non-aggregated expression in the SELECT list.",
        example_sql="SELECT a, COUNT(*) FROM t GROUP BY ALL",
        tags=("group by all",),
    ),
    Rule(
        id="R023",
        title="GROUPING SETS / CUBE grammar support differs",
        category="distinct_groupby",
        severity="medium",
        trap="A multi-grouping aggregation written with GROUPING SETS/CUBE parses on one engine and not the other.",
        athena_behavior="Trino/Athena supports `GROUP BY GROUPING SETS (...)`, `GROUP BY CUBE(...)`, and `GROUP BY ROLLUP(...)` natively.",
        bigquery_behavior="BigQuery's `GROUP BY` grammar accepts `ROLLUP(...)` but not `GROUPING SETS (...)` or `CUBE(...)`; those must be rewritten as a `UNION ALL` of separate `GROUP BY` queries.",
        example_sql="SELECT a, b, COUNT(*) FROM t GROUP BY CUBE(a, b)",
        tags=("grouping sets", "cube(", "rollup("),
    ),
    Rule(
        id="R024",
        title="Unsuffixed integer literal default width differs",
        category="type_coercion",
        severity="medium",
        trap="A large bare integer literal overflows on one engine and not the other, in the same expression.",
        athena_behavior="Trino's unsuffixed integer literals default to a 32-bit `INTEGER`; a literal or an intermediate result between 2^31 and 2^63 can raise an 'integer overflow' error unless the literal or expression is explicitly widened to `BIGINT`.",
        bigquery_behavior="BigQuery's integer literals are always 64-bit `INT64`; there is no 32-bit integer literal overflow case to worry about.",
        example_sql="SELECT a * 3000000000 FROM t",
        tags=(),
    ),
    Rule(
        id="R025",
        title="NULL-safe cast function name differs",
        category="type_coercion",
        severity="low",
        trap="A cast meant to return NULL instead of erroring uses a different keyword on each engine.",
        athena_behavior="Trino/Athena exposes `TRY_CAST(expr AS type)`, returning NULL instead of raising on a failed conversion.",
        bigquery_behavior="BigQuery exposes the equivalent as `SAFE_CAST(expr AS type)`.",
        example_sql="SELECT TRY_CAST(a AS INTEGER) FROM t",
        tags=("try_cast", "safe_cast"),
        notes="sqlglot already renames this automatically on transpile.",
    ),
    Rule(
        id="R026",
        title="Array-of-struct literal constructor syntax differs entirely",
        category="type_coercion",
        severity="medium",
        trap="A hand-written composite literal is not just semantically different -- it fails to parse at all on the other engine.",
        athena_behavior="Trino/Athena builds an array of rows with `ARRAY[ROW(1, 'a'), ROW(2, 'b')]`, typed as `ARRAY(ROW(...))`.",
        bigquery_behavior="BigQuery builds the equivalent with `[STRUCT(1, 'a'), STRUCT(2, 'b')]`, typed as `ARRAY<STRUCT<...>>`. Neither literal syntax is accepted by the other engine's parser.",
        example_sql="SELECT ARRAY[ROW(1, 'a'), ROW(2, 'b')] FROM t",
        tags=("array[row(", "struct("),
    ),
    Rule(
        id="R027",
        title="UNNEST in FROM needs an explicit CROSS JOIN on Athena, is implicit on BigQuery",
        category="distinct_groupby",
        severity="medium",
        trap="Flattening an array column parses differently and one form is simply invalid on the other engine.",
        athena_behavior="Trino/Athena requires an explicit `CROSS JOIN UNNEST(arr) AS t(val)` in the FROM clause, including an explicit column alias for the unnested value.",
        bigquery_behavior="BigQuery allows `UNNEST(arr)` to appear directly as a comma-separated item in FROM (`FROM t, UNNEST(t.arr) AS val`) without an explicit CROSS JOIN keyword.",
        example_sql="SELECT val FROM t CROSS JOIN UNNEST(t.arr) AS u(val)",
        tags=("unnest",),
    ),
    Rule(
        id="R028",
        title="UNNEST WITH OFFSET is BigQuery-only syntax",
        category="array_indexing",
        severity="low",
        trap="A query that recovers the position of each unnested element in one step only works on one engine.",
        athena_behavior="Trino/Athena has no `WITH OFFSET` clause; getting each element's position alongside its value requires a separate unnest of a generated index array.",
        bigquery_behavior="BigQuery's `UNNEST(arr) AS val WITH OFFSET AS idx` returns each element together with its 0-based position in a single unnest.",
        example_sql="SELECT val, idx FROM t, UNNEST(t.arr) AS val WITH OFFSET AS idx",
        tags=("with offset",),
    ),
)

RULES_BY_ID: dict[str, Rule] = {rule.id: rule for rule in RULES}

assert len(RULES_BY_ID) == len(RULES), "duplicate rule id in catalog"
assert all(r.category in CATEGORIES for r in RULES), "rule with an uncatalogued category"


def get_rule(rule_id: str) -> Rule:
    """Look up a single rule by id, raising KeyError with a clear message if absent."""
    try:
        return RULES_BY_ID[rule_id]
    except KeyError as exc:
        raise KeyError(f"No such rule id: {rule_id!r}") from exc


def rules_by_category(category: str) -> tuple[Rule, ...]:
    """Return every rule in a given category, in catalog order."""
    return tuple(r for r in RULES if r.category == category)
