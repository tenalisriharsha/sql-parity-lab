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
  screenshots/       Terminal screenshots embedded in the README

examples/
  ci_gate_example.json   Runnable example config for `ci-gate --config`

scripts/
  generate_rule_catalog.py   Regenerates docs/RULE_CATALOG.md
  capture_screenshots.py     Captures the README preview screenshots

.github/workflows/
  ci.yml           Installs the package and runs the test suite
  ci-gate.yml      Smoke-tests `ci-gate --config examples/ci_gate_example.json`
```

Planned additions for later phases (`terraform/`) are described below;
nothing under that name exists yet.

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
- [ ] **Phase 5 -- Terraform modules.** An Athena workgroup + Glue
  catalog module and a BigQuery dataset module, validated with
  `terraform fmt -check`, `terraform validate`, and mocked-provider
  tests only -- never `terraform apply`.
- [ ] **Phase 6 -- Manual real-engine profile.** An explicitly opt-in,
  never-automated profile documented in the README for checking the
  lab's rule catalog and detector output against a real Athena/BigQuery
  account, for users who have credentials and want to verify a specific
  rule by hand.

## Where to resume

Phases 1-4 are code-complete; the test suite (254 tests as of the last
tester pass, before Phase 4's own tests are added) still passes
unmodified. Phase 4's new module (`ci_gate.py` and the `ci-gate` CLI
command) is implemented and manually verified against real runs --
ad hoc before/after pairs that newly trip a parity rule, a genuine
engine-model divergence, and a cost regression all at once, and a
config-driven batch run against `examples/ci_gate_example.json` that
passes as checked in -- but has no tests of its own yet; those are added
independently from this plan, the README, and the code's own
docstrings/`--help` output. Start **Phase 5** next:

1. Add `terraform/athena/` (workgroup + Glue catalog database/table
   resources) and `terraform/bigquery/` (dataset + table resources)
   modules whose schema/partitioning mirror what a user would hand to
   `sql-parity-lab cost`/`diff` via `--schema`/`--partition-column`, so
   the lab's documented catalog and a user's real infrastructure
   declaration can stay in sync by eye.
2. Validate with `terraform fmt -check` and `terraform validate` only.
   Per the project's own ground rules (see the Vision section and
   README's "What this is not"), **never** run `terraform apply` or
   `terraform plan` against a real account, including in CI -- use the
   mocked-provider testing pattern (`terraform test` with a `mock_provider`
   block, or an equivalent fixture) so the modules are exercised without
   any real AWS/GCP credentials.
3. Add a GitHub Action step (or a new workflow) that runs `fmt -check` +
   `validate` (+ the mocked tests) on every PR touching `terraform/`,
   documented in the README alongside the existing CI workflows.
4. Document the new modules' inputs/outputs in the README's "How it
   works" and CLI reference is not applicable here (Terraform, not CLI);
   add a short `docs/TERRAFORM.md` design doc matching the
   `COST_MODEL.md`/`CI_GATE.md` pattern: what each module provisions,
   what's deliberately not modeled (e.g. IAM policies beyond the minimum
   needed for the workgroup/dataset to function, cross-account access),
   and the explicit never-apply rule.
5. After Phase 5, only **Phase 6** (the manual real-engine profile)
   remains before the project can be marked COMPLETE -- see its
   description above; it is a README-documented, explicitly opt-in
   profile, not something this repo runs itself, so it may end up being
   mostly a documentation addition plus a thin script a user runs by
   hand with their own credentials.

STATUS: IN_PROGRESS
