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
  cli.py           click CLI: rules / show / transpile / check
  __main__.py      `python -m sql_parity_lab` entry point

docs/
  RULE_CATALOG.md  Generated from catalog.py -- do not hand-edit
  screenshots/     Terminal screenshots embedded in the README

scripts/
  generate_rule_catalog.py   Regenerates docs/RULE_CATALOG.md
  capture_screenshots.py     Captures the README preview screenshots

.github/workflows/
  ci.yml           Installs the package and runs the test suite
```

Planned additions for later phases (`gen/`, `engines/`, `cost/`,
`ci_gate/`, `terraform/`) are described below; nothing under those names
exists yet.

## Phased build plan

- [x] **Phase 1 -- Scaffold + core foundation.** Package scaffold,
  pyproject packaging, the rule catalog (28 documented rules across all
  10 required categories), the sqlglot transpile wrapper, the heuristic
  rule detector, and the `sql-parity-lab` CLI (`rules`, `show`,
  `transpile`, `check`). README, PROGRESS.md, LICENSE, CI workflow,
  generated rule-catalog doc, and terminal preview screenshots.
- [ ] **Phase 2 -- Differential test-data + local engine models.**
  Hypothesis-based property test-data generation per SQL type; a DuckDB
  adapter that runs a query under documented Athena-like and
  BigQuery-like dialect shims (e.g. DuckDB's own dialect settings plus
  pre/post-processing to approximate each engine's division, NULL
  ordering, and array-indexing semantics); a differential runner that
  executes a query under both models and reports which rows differ and
  which catalog rule explains why; optional adapters for a local Trino
  or the BigQuery emulator, used only when installed.
- [ ] **Phase 3 -- Cost model.** Bytes-scanned estimation from table
  statistics/partitioning metadata, Athena per-TB-scanned pricing and
  BigQuery on-demand pricing, partition-pruning awareness, and a
  cost-regression comparator between two versions of a query.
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

Phase 1 is complete and tested. Start **Phase 2** next:

1. Add `sql_parity_lab/gen/` with Hypothesis strategies for generating
   small typed tables (int, float, string, timestamp, array columns)
   plus edge-case values called out in the catalog (NULL, 0, negative
   numbers, out-of-range array indices, boundary timestamps).
2. Add `sql_parity_lab/engines/duckdb_engine.py`: load generated data
   into DuckDB, run a query, and document exactly which DuckDB settings
   / query rewrites approximate Athena vs. BigQuery semantics for each
   catalog rule category -- DuckDB does not natively match either
   engine's defaults, so this shim layer needs its own short design doc
   before writing code (`docs/ENGINE_MODELS.md`).
3. Add a `sql_parity_lab/diff.py` differential runner: run the same
   query through both engine models, diff the result sets row-by-row,
   and for every differing row try to attach the catalog rule ID that
   explains the difference.
4. Wire a new `sql-parity-lab diff` CLI command on top of that runner.
5. Leave the cost model, CI gate, and Terraform modules for Phases 3-5;
   do not start them before Phase 2's engine models exist, since the
   cost model and CI gate will need to call into `diff.py`.

STATUS: IN_PROGRESS
