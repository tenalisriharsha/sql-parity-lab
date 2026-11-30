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
  cli.py           click CLI: rules / show / transpile / check / diff / cost / cost-diff
  __main__.py      `python -m sql_parity_lab` entry point

docs/
  RULE_CATALOG.md    Generated from catalog.py -- do not hand-edit
  ENGINE_MODELS.md   Design doc for the DuckDB engine models: scope, how each
                     rewrite works, what's deliberately not modeled
  COST_MODEL.md      Design doc for the cost model: pricing sources, what the
                     bytes-scanned estimate models, what's deliberately not modeled
  screenshots/       Terminal screenshots embedded in the README

scripts/
  generate_rule_catalog.py   Regenerates docs/RULE_CATALOG.md
  capture_screenshots.py     Captures the README preview screenshots

.github/workflows/
  ci.yml           Installs the package and runs the test suite
```

Planned additions for later phases (`cost/`, `ci_gate/`, `terraform/`)
are described below; nothing under those names exists yet.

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
- [ ] **Phase 4 -- CI gate.** A CLI subcommand and GitHub Action that run
  the detector and cost model against the queries changed in a PR and
  fail the build on a newly introduced parity trap or a cost regression
  above a configurable threshold.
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

Phases 1-3 are code-complete; the test suite (169 tests as of the last
tester pass) still passes unmodified. Phase 3's new modules (`cost/` and
the `cost`/`cost-diff` CLI commands) are implemented and manually verified
against real runs (see `docs/COST_MODEL.md` and the CLI `--help` output
for their documented behavior) but have no tests of their own yet --
those are added independently from this plan, the README, and the code's
own docstrings/`--help` output. Start **Phase 4** next:

1. Add a `sql-parity-lab ci-gate` CLI command (and/or a
   `sql_parity_lab/ci_gate/` module if the logic grows beyond a thin CLI
   wrapper) that runs `detect.check_rules` and `diff.run_diff` against the
   query/queries changed in a PR, plus `cost.compare.compare_cost` for a
   before/after cost regression, and fails (exit 1) if either a parity
   trap is newly introduced or the cost regression exceeds a configurable
   threshold.
2. Per the Phase 2 scope note below, call both `check` and `diff` (not
   `diff` alone) for parity coverage, since `diff.py`'s engine models only
   cover R001-R005.
3. Add a GitHub Action (`.github/workflows/`) that wires the new CLI
   command into a PR check, documented in the README alongside the
   existing CI workflow.
4. Leave Terraform modules for Phase 5.
5. Phase 2 scope note, still relevant for the CI gate: the engine models
   in `engines/duckdb_engine.py` only cover R001-R005. A query that trips
   a different catalog rule will report "no divergence" from `diff` even
   though `check` flags it -- the CI gate should call both `check` and
   `diff` rather than relying on `diff` alone for full catalog coverage.
   See `docs/ENGINE_MODELS.md` for the full reasoning.
6. Phase 3 scope note for the CI gate: the cost estimator needs real
   `--row-count`/`--avg-bytes`/partition info supplied by the caller --
   it has no way to discover a real table's statistics on its own (by
   design; see `docs/COST_MODEL.md`), so the CI gate will need a way for
   a repo to declare its own tables' stats (e.g. a small config file) if
   it's going to run unattended.

STATUS: IN_PROGRESS
