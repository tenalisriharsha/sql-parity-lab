# Progress

## Vision

`sql-parity-lab` is a differential-testing lab for SQL that finds where
the *same query text* means something different on AWS Athena (Trino
engine) than it does on Google BigQuery. It is not a live-engine
diffing tool: it works from a hand-curated catalog of documented
semantic and syntactic differences between the two engines (integer vs.
float division, NULL ordering defaults, timestamp/timezone handling,
array indexing base, date/timestamp parsing and formatting, rounding,
DISTINCT/GROUP BY edge cases, regex dialect differences, approximate
functions, and type coercion), a sqlglot-based transpiler/detector that
flags which of those rules a given query might trip over, and (in later
phases) property-based test-data generation, local engine models
(DuckDB with documented dialect shims, optional BigQuery emulator /
local Trino adapters), a cost model for bytes-scanned pricing on each
engine, a CI gate that fails a PR on a parity break or cost regression,
and Terraform modules (validated via `fmt`/`validate`/mocked-provider
tests, never applied) describing the matching Athena workgroup/Glue
catalog and BigQuery dataset.

Parity results always come from the documented rule catalog and local
engine models, never from running a real Athena or BigQuery query
against a live account, unless a user explicitly opts into the manual
real-engine profile described in the README -- and that profile is
never run unattended or in CI.

## Architecture

```
sql_parity_lab/
  catalog.py      Rule dataclass + the rule catalog (source of truth)
  dialects.py      Lab engine name -> sqlglot dialect name mapping
  transpile.py     sqlglot-based transpile wrapper with typed results
  detect.py        Heuristic rule-matching against a raw SQL query
  diff.py          Differential runner: same query, both engine models, row diff
  gen/
    schema.py        ColumnType/ColumnSpec/TableSpec + CLI schema string parsing
    strategies.py     Hypothesis-based row generation (deterministic per seed)
  engines/
    duckdb_engine.py  DuckDB table loading + Athena/BigQuery model SQL rewriting
  cost/
    pricing.py        Athena/BigQuery per-TB on-demand pricing constants + cost math
    estimator.py      TableStats + bytes-scanned estimate (column + partition pruning)
    compare.py        Before/after cost-regression comparator between two queries
  ci_gate.py       Combines check/diff/cost-diff into one before/after pass/fail
                   verdict per query; JSON config loader for unattended use
  cli.py           click CLI: rules / show / transpile / check / diff / cost /
                   cost-diff / ci-gate
  __main__.py      `python -m sql_parity_lab` entry point

docs/
  RULE_CATALOG.md    Generated from catalog.py -- do not hand-edit
  ENGINE_MODELS.md   Design doc for the DuckDB engine models: scope, how each
                     rewrite works, what's deliberately not modeled
  COST_MODEL.md      Design doc for the cost model: pricing sources, what the
                     bytes-scanned estimate models, what's deliberately not modeled
  CI_GATE.md         Design doc for the CI gate: the three signals, "newly
                     introduced" semantics, config file format, what's out of scope
  TERRAFORM.md       Design doc for the Terraform modules: what each provisions,
                     inputs/outputs, type mappings, what's deliberately not modeled
  screenshots/       Terminal screenshots embedded in the README

examples/
  ci_gate_example.json   Runnable example config for `ci-gate --config`

scripts/
  generate_rule_catalog.py   Regenerates docs/RULE_CATALOG.md
  capture_screenshots.py     Captures the README preview screenshots

terraform/
  athena/            Glue catalog database/table + Athena workgroup module
  bigquery/          BigQuery dataset + table module

.github/workflows/
  ci.yml           Installs the package and runs the test suite
  ci-gate.yml      Smoke-tests `ci-gate --config examples/ci_gate_example.json`
  terraform.yml    fmt/validate/test (mocked provider) for both terraform/ modules
```

## Phased build plan

- [x] **Phase 1 -- Scaffold + core foundation.** Package scaffold,
  pyproject packaging, the rule catalog (28 documented rules across all
  10 required categories), the sqlglot transpile wrapper, the heuristic
  rule detector, and the `sql-parity-lab` CLI (`rules`, `show`,
  `transpile`, `check`). README, PROGRESS.md, LICENSE, CI workflow,
  generated rule-catalog doc, and terminal preview screenshots.
- [x] **Phase 2 -- Differential test-data + local engine models.**
  Hypothesis-based property test-data generation (`gen/strategies.py`)
  for five column types (int, float, string, timestamp, array_int),
  mixing in the catalog's own edge cases (NULL, zero, negative numbers,
  boundary timestamps, empty arrays) and deterministic per seed; a
  DuckDB adapter (`engines/duckdb_engine.py`) that rewrites a parsed
  query's AST to approximate Athena and BigQuery runtime behavior for
  the five rules where "same query text, different result" actually
  holds (R001-R005: integer division, division by zero, CAST rounding,
  ORDER BY NULL defaults -- see `docs/ENGINE_MODELS.md` for why those
  five and not the rest of the catalog, and exactly how each rewrite
  works); a differential runner (`diff.py`) that runs a query under both
  models against the same generated table and reports which rows (or
  which whole-query error) diverge; a `sql-parity-lab diff` CLI command
  that gates like `check` does (exit 1 on divergence). No optional local
  Trino/BigQuery-emulator adapters were added -- not needed yet since
  DuckDB alone already covers the five modeled rules; revisit only if a
  later phase needs a rule the DuckDB shim can't approximate.
- [x] **Phase 3 -- Cost model.** `sql_parity_lab/cost/pricing.py` hardcodes
  Athena's $5.00/TB and BigQuery's $6.25/TiB on-demand rates (cited from
  each provider's pricing page) as pure functions from bytes scanned to
  dollars. `cost/estimator.py` builds `TableStats` on top of the existing
  `gen/schema.py` `TableSpec`/`ColumnSpec` shapes (row count, per-column
  average bytes, optional partition column/count) and estimates bytes
  scanned for a query by modeling column pruning (only referenced columns,
  anywhere in the query, are billed) and a narrow, documented form of
  partition pruning (a top-level equality predicate on the declared
  partition column). `cost/compare.py` adds a before/after cost-regression
  comparator with a percentage-growth threshold. New `sql-parity-lab cost`
  and `cost-diff` CLI commands expose both (the latter gates like `check`/
  `diff` do: exit 1 on a regression past `--threshold-pct`). See
  `docs/COST_MODEL.md` for the full design and what's deliberately not
  modeled (row-group-level pruning, join fan-out, compression).
- [x] **Phase 4 -- CI gate.** `sql_parity_lab/ci_gate.py` combines three
  existing signals -- `detect.detect_rules` (parity), `diff.run_diff`
  (engine-model divergence, R001-R005 only), and `cost.compare.compare_cost`
  (bytes-scanned regression) -- into one pass/fail verdict per query,
  comparing the query's text before and after a change and flagging only
  what the change *newly* introduces (a rule id absent before and present
  after, a divergence absent before and present after, or cost growth past
  a threshold), the same before/after semantics `cost-diff` already
  established in Phase 3. The new `sql-parity-lab ci-gate` CLI command
  runs either one ad hoc before/after query pair (CLI flags, mirroring
  `cost-diff`) or every query pair declared in a JSON config file
  (`--config`, the shape meant for unattended use, since the divergence/
  cost signals need real table statistics this tool cannot discover on its
  own). `examples/ci_gate_example.json` is a runnable, checked-in example
  (passes as-is); `.github/workflows/ci-gate.yml` runs it on every push/PR
  as a smoke test. See `docs/CI_GATE.md` for the full design, the config
  file format, and what's explicitly out of scope -- most importantly,
  this tool does not extract "the queries that changed" from a PR diff on
  its own; the caller always supplies explicit before/after SQL text.
- [x] **Phase 5 -- Terraform modules.** `terraform/athena/` (Glue
  catalog database + external Parquet table + Athena workgroup) and
  `terraform/bigquery/` (dataset + table, with optional day time
  partitioning) each take the same `columns = [{name, type}, ...]` +
  optional `partition_column` input shape the lab's own `--schema`/
  `--partition-column` CLI flags use, mapping the five lab column types
  (int/float/string/timestamp/array_int) onto each engine's native
  types (see `docs/TERRAFORM.md` for the exact tables). Both modules
  declare `required_version >= 1.9.0` so their `partition_column`
  variable validation can cross-reference `columns` (rejecting an
  unknown column name, and for BigQuery, a column not declared with
  type `timestamp`, since BigQuery time partitioning needs a
  TIMESTAMP/DATE/DATETIME field). Validated with `terraform fmt -check`
  and `terraform validate` (no credentials needed, never contacts a
  real account) plus manual `terraform test` runs against a
  `mock_provider` block exercising both the happy path (partition key
  wiring) and the validation failures -- confirmed passing by hand
  during this phase; the checked-in `*.tftest.hcl` suite itself is
  added independently of this plan. **Never `terraform plan` or `apply`
  against a real account, including in CI** -- enforced by
  `.github/workflows/terraform.yml`, which only runs `fmt`/`init`/
  `validate`/`test` per module on every push/PR touching `terraform/`.
- [x] **Phase 6 -- Manual real-engine profile.** `scripts/real_engine_check.py`
  is the one explicitly opt-in, never-automated exception to "this lab
  never touches a real engine": it takes a catalog rule id and a
  `--engine {athena,bigquery}` connection profile (`--athena-database`/
  `--athena-workgroup`/`--athena-output-location`/`--region` for Athena,
  `--bigquery-project` for BigQuery), runs that rule's cataloged
  `example_sql` (or a user-supplied query/`--file`, for checking against
  their own table) against a real, user-configured account via `boto3`
  or `google-cloud-bigquery`, and prints the live result next to the
  catalog's documented Athena/BigQuery behavior so a user can eyeball
  agreement by hand. Every invocation requires an explicit
  `--i-understand-this-costs-money` flag; the script is never invoked by
  `check`/`diff`/`cost`/`ci-gate` or any other part of this repo, and
  `.github/workflows/*.yml` never runs it. `boto3`/`google-cloud-bigquery`
  are optional extras (`pip install -e ".[athena]"` / `".[bigquery]"` /
  `".[real-engine]"` for both), not base dependencies, so the core
  package stays dependency-light. Verified by hand: `--help`, every
  argument-validation error path (missing `--i-understand-this-costs-money`,
  missing engine-specific flags, unknown rule id, missing optional client
  library), and a real `boto3` call against Athena with deliberately
  invalid credentials (clean `ClientError` message, not a traceback, per
  `pyproject.toml`'s `[project.optional-dependencies]` extras).

## Where to resume

All six phases are code-complete. The Python test suite (302 tests)
passes. Both Terraform modules (`terraform/athena/`, `terraform/bigquery/`)
pass `terraform fmt -check`, `terraform validate`, and their checked-in
`terraform test` suites (12 and 11 runs respectively) against both the
CI-pinned Terraform 1.9.8 and a newer local Terraform -- fixed during
this phase after PR #4 CI was failing `validate (athena)`/
`validate (bigquery)`: both modules' `partition_column` validation used
`var.partition_column == null || contains(...)`, and Terraform 1.9.8's
`terraform test` does not reliably short-circuit `||` before evaluating
`contains()` with a `null` second argument (reproduced locally against
the exact pinned 1.9.8 binary; a `cond ? true : contains(...)` ternary
does not have this bug and passes on both versions) -- see
`terraform/athena/variables.tf` and `terraform/bigquery/variables.tf`.

The README's Preview section now has 14 screenshots (`docs/screenshots/`):
the original 12 covering every CLI command, plus two for
`scripts/real_engine_check.py` (`--help`, and refusing to run without
`--i-understand-this-costs-money`) added in Phase 6.

The full README Quick Start was re-run verbatim in a clean `git clone`
+ fresh venv + `pip install -e .` during this phase and matches the
checked-in behavior exactly.

Known limitations (see also `docs/ENGINE_MODELS.md`/`docs/COST_MODEL.md`
for the detailed ones):

- `scripts/real_engine_check.py`'s BigQuery and Athena code paths could
  only be exercised against deliberately invalid credentials during
  development (no real AWS/GCP account was available) -- the argument
  parsing, opt-in guard, rule lookup, and error-handling paths are all
  verified by hand, but a real successful query execution against a live
  account has not been.
- `diff` only models R001-R005; the other 23 catalog rules are
  detection-only (`check`), not differential-tested.
- The cost model (`docs/COST_MODEL.md`) does not model row-group-level
  pruning, join fan-out, or compression.

Future ideas (not planned, just notes): extend `diff`'s DuckDB models to
cover more of the catalog (timestamp/timezone rules look most tractable
next); a `--queries-from-diff` mode for `ci-gate` that extracts changed
SQL literals from a git diff instead of requiring explicit before/after
text; a hosted/cached version of the cost model's per-TB pricing
constants instead of hardcoding them.

STATUS: COMPLETE
