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
- [ ] **Phase 6 -- Manual real-engine profile.** An explicitly opt-in,
  never-automated profile documented in the README for checking the
  lab's rule catalog and detector output against a real Athena/BigQuery
  account, for users who have credentials and want to verify a specific
  rule by hand.

## Where to resume

Phases 1-5 are code-complete. The Python test suite (302 tests as of
this phase, unchanged by it since Phase 5 added no Python code) passes
unmodified. Phase 5's Terraform modules (`terraform/athena/`,
`terraform/bigquery/`) are implemented and manually verified: `terraform
fmt -check` and `terraform validate` pass for both with no credentials,
and a hand-written `mock_provider` plan (not checked in -- see below)
confirmed partition-key wiring, the type maps, and both
`partition_column` validation failures behave as documented. Neither
module has a checked-in `*.tftest.hcl` suite yet; `terraform test` with
zero test files currently reports "0 passed, 0 failed" and exits `0`,
which is why `.github/workflows/terraform.yml` already runs `terraform
test` unconditionally -- it will pick up real tests the moment they
land without a workflow change. Start **Phase 6** next -- the last
phase before COMPLETE:

1. Add a README section documenting the **manual real-engine profile**:
   an explicitly opt-in way for a user with their own AWS/GCP
   credentials to verify a specific catalog rule (e.g. R001, integer
   division) against a live Athena workgroup or BigQuery project --
   likely a short script under `scripts/` that takes a rule id and a
   profile/connection flag, runs the rule's example query against both
   a configured real engine and prints the result next to the catalog's
   documented behavior, letting the user eyeball agreement by hand.
2. The profile must never run unattended or in CI, and must never be
   invoked by any other command in this repo (`check`/`diff`/`cost`/
   `ci-gate` all stay fully local). Document this explicitly in both the
   README and the script's own `--help`.
3. It is fine for this to end up mostly documentation plus a thin
   script -- the Vision and "What this is not" sections already commit
   this project to never running real engine queries itself, so the
   script's job is just to make that *possible* for a user who opts in
   with their own credentials, not to add it to any automated path.
4. Once Phase 6 lands: do one more full pass -- reread the whole README
   top to bottom as a newcomer would, confirm the Quick Start commands
   still work verbatim in a clean checkout, confirm all 11+ preview
   screenshots still match current CLI output, run the full pytest
   suite plus `terraform fmt -check`/`validate`/`test` for both modules,
   write `DAILY_REPORT.md` summarizing what was built across every
   phase/night, known limitations, and future ideas, and only then set
   STATUS to COMPLETE.

STATUS: IN_PROGRESS
