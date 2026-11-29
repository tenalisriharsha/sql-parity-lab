# Engine models: how DuckDB stands in for Athena and BigQuery

`sql_parity_lab.engines.duckdb_engine` runs one query twice against the
same generated DuckDB table -- once rewritten to approximate Athena/Trino
runtime semantics ("the Athena model"), once rewritten to approximate
BigQuery runtime semantics ("the BigQuery model") -- so `sql_parity_lab.diff`
can show where the two results actually disagree, instead of only
flagging that a query *might* disagree the way `detect.py` does.

DuckDB is neither engine. This document is the design record for exactly
which catalog rules the shim layer can approximate this way, how, and
which rules it deliberately leaves alone.

## Scope: only "same text, different result" rules

The lab's own premise (see the README) is "the same query text means
something different on each engine." That premise only holds for rules
where the identical SQL text is valid on *both* engines and the two
engines silently disagree on what it computes -- an implicit default or
a runtime arithmetic rule, not a syntax difference.

Array indexing (R013), regex function names (R015-R017), approximate
function names (R018-R020), `GROUP BY ALL` (R022) and the rest of the
syntax-shaped rules fail that test: BigQuery's `arr[OFFSET(n)]` is not
valid Athena syntax and vice versa, so there is no single query text to
run unmodified on both engines. Those rules stay `detect.py`/`transpile.py`
territory. The engine models in this phase cover exactly the five rules
that are genuinely "same text, different number":

| Rule | Category | What the model does |
|------|-----------|----------------------|
| R001 | arithmetic | `/` on two integer operands: truncating integer division (Athena) vs. always-float division (BigQuery) |
| R002 | arithmetic | Division by zero: error for int/int (both models, see below), Infinity for float (Athena-native), error for any numeric type (BigQuery) |
| R003 | arithmetic | `CAST(<float> AS <int type>)`: truncate toward zero (Athena) vs. round-half-away-from-zero (BigQuery) |
| R004 | null_handling | `ORDER BY x` (ASC, ascending) with no explicit `NULLS` clause: `NULLS LAST` (Athena) vs. `NULLS FIRST` (BigQuery) |
| R005 | null_handling | `ORDER BY x DESC` with no explicit `NULLS` clause: `NULLS FIRST` (Athena) vs. `NULLS LAST` (BigQuery) |

## Why DuckDB needs rewriting at all

Measured directly against DuckDB 2.0 (see the shell transcript this
section is based on):

- `7 / 2` is `3.5` -- DuckDB's native `/` always does float division,
  which already matches BigQuery's rule but not Athena's.
- `7 / 0` is `Infinity`, even for two integer literals -- DuckDB never
  raises for division by zero, matching neither engine's integer-division
  error behavior.
- `CAST(2.5 AS INTEGER)` on a *literal* is `3` (round-half-away-from-zero,
  matching BigQuery's documented CAST rounding rule) -- but on a *column*
  it's `2`: DuckDB constant-folds a literal CAST at parse time using one
  rounding rule, then uses round-half-to-even at runtime for the vectorized
  column path every real query actually takes. Both engine models need an
  explicit rounding primitive rather than relying on DuckDB's native CAST.
- `TRUNC(x)` truncates toward zero for floats, which is exactly the
  primitive Athena's CAST rounding needs and DuckDB's own CAST doesn't do.
- `round(x)` on a float *column* rounds half-away-from-zero (`round(2.5)`
  is `3.0`, `round(-2.5)` is `-3.0`), which is exactly the primitive
  BigQuery's CAST rounding needs and DuckDB's own CAST doesn't reliably do.
- `error('message')` raises a DuckDB runtime error from inside a `CASE`
  expression, which is the primitive used to model "this engine raises
  here."
- Lists are 1-based (`[10,20,30][1]` is `10`) and an out-of-range or
  zero index returns `NULL` rather than erroring -- noted here because
  it is *why* array indexing (R013) is out of scope above: DuckDB's
  native behavior already happens to equal Athena's, so there is nothing
  for a "both models" comparison to show without separately modeling
  BigQuery's `SAFE_OFFSET`-vs-`OFFSET` error behavior (R014), which this
  phase does not attempt.

So the shim layer's job, per rule:

- **R001/R002 (division):** parse the query, and for every `/` where
  both operands are statically known (from the caller-supplied schema)
  to be the lab's `int` column type, replace the node with a `CASE`
  expression: raise via `error(...)` when the divisor is zero, otherwise
  `CAST(TRUNC(left / right) AS BIGINT)` for the Athena model or plain
  `CAST(left AS DOUBLE) / CAST(right AS DOUBLE)` for the BigQuery model
  (itself wrapped in the same zero-check, since BigQuery errors on any
  numeric division by zero). A `/` where either operand's type can't be
  determined statically (a non-column expression, or a schema that
  doesn't name the column) is left as DuckDB's native float division on
  both models -- this is a known blind spot, not a silent wrong answer:
  both models get the same (DuckDB-native) treatment, so no false
  divergence is reported, but a real Athena-side divergence on an
  unresolvable expression will be missed.
- **R003 (CAST rounding):** for every `CAST(<expr> AS <int type>)` where
  `<expr>`'s static type is the lab's `float` column type, the Athena
  model rewrites it to `CAST(TRUNC(CAST(<expr> AS DOUBLE)) AS BIGINT)`;
  the BigQuery model rewrites it to `CAST(round(CAST(<expr> AS DOUBLE))
  AS BIGINT)`. Both rewrites are necessary: DuckDB's native CAST only
  rounds half-away-from-zero for constant-folded literals, not for the
  column values every real query actually casts. (BigQuery also errors
  on out-of-range values; that part of R003 is not modeled.)
- **R004/R005 (NULL ordering):** for every `ORDER BY` item, the
  `nulls_first` flag is set directly from a small per-engine, per-`DESC`
  lookup table (Athena: ASC -> last, DESC -> first; BigQuery: ASC ->
  first, DESC -> last) before rendering. This intentionally overwrites
  whatever the source dialect's parser filled in, including an explicit
  `NULLS FIRST`/`NULLS LAST` already present in the query text -- the
  model always shows "what happens with no explicit clause," which is
  the rule being demonstrated. A query that already pins its NULL
  ordering explicitly will show a (expected, not a real-world) divergence
  here; that is a known, documented limitation, not a bug.

Both rewritten trees are rendered with sqlglot's `duckdb` write dialect
and executed with `PRAGMA threads=1` so that a plain, unordered,
single-table scan returns rows in insertion order -- `diff.py` relies on
that to align the two models' result sets row-for-row via an internal
`__rid` column that `load_table` adds to every generated table.

## What's deliberately not modeled yet

- Timestamp/timezone semantics (R006-R008) and date-format tokens
  (R009-R010): need a documented zone-conversion and format-token shim of
  their own; left for a later phase.
- String case folding (R011-R012), regex dialects (R015-R017),
  approximate functions (R018-R020), the rest of DISTINCT/GROUP BY
  (R021-R023, R027-R028), and array/struct literals (R026): syntax-shaped
  rules per the scope rule above, already covered by `detect.py`.
- Array indexing/out-of-bounds (R013-R014), array-of-struct literal
  syntax (R026): same reason -- no single query text valid on both
  engines to run through one differential pass. A real differential
  check for these would need to generate one query text *per engine*
  and compare the two outputs rather than running one text on both,
  which is a different shape of runner than `diff.py`'s "same text, two
  models."
- Integer literal overflow width (R024): DuckDB's literals aren't 32-bit
  by default, so reproducing Athena's overflow would require tracking
  literal width through arbitrary arithmetic, not just a single
  division/cast node; left for a later phase if it turns out to matter
  in practice.
