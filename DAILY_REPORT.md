# Daily Report

Summary of everything built across every phase of `sql-parity-lab`, a
differential-testing lab for SQL that catalogs where the same query
text means something different on AWS Athena (Trino) than it does on
Google BigQuery.

## What was built, by phase

**Phase 1 -- Scaffold + core foundation.** The package scaffold,
`pyproject.toml` packaging, the rule catalog (`sql_parity_lab/catalog.py`,
28 documented rules across 10 categories: arithmetic, null handling,
timestamp/timezone, date parsing/formatting, string case, array
indexing, regex dialects, approximate functions, DISTINCT/GROUP BY, and
type coercion), a sqlglot-based transpile wrapper, a heuristic rule
detector, and the `sql-parity-lab` CLI's first four commands (`rules`,
`show`, `transpile`, `check`). Plus README, PROGRESS.md, LICENSE, the
`ci.yml` workflow, a generated `docs/RULE_CATALOG.md`, and the first
terminal preview screenshots.

**Phase 2 -- Differential test-data + local engine models.**
Hypothesis-based property test-data generation (`gen/strategies.py`) for
five column types (int, float, string, timestamp, array_int), mixed
with the catalog's own documented edge cases and deterministic per
seed. A DuckDB adapter (`engines/duckdb_engine.py`) that rewrites a
query's AST to approximate Athena and BigQuery runtime behavior for the
five rules where it's actually possible (R001-R005: integer division,
division by zero, CAST rounding, and the two `ORDER BY` NULL-default
rules). A differential runner (`diff.py`) and the `diff` CLI command,
which runs a query under both models against the same generated table
and reports which rows (or whole-query error) diverge, exiting non-zero
on divergence so it can gate CI.

**Phase 3 -- Cost model.** `cost/pricing.py` hardcodes Athena's
$5.00/TB and BigQuery's $6.25/TiB on-demand rates as pure functions.
`cost/estimator.py` estimates bytes scanned from declared table
statistics, modeling column pruning (only referenced columns are
billed) and a narrow, documented form of partition pruning (a top-level
equality predicate on the declared partition column). `cost/compare.py`
adds a before/after cost-regression comparator. New `cost` and
`cost-diff` CLI commands expose both, the latter gating like `check`/
`diff` do.

**Phase 4 -- CI gate.** `ci_gate.py` combines `check`, `diff`, and
`cost-diff` into one pass/fail verdict per query, comparing a query's
text before and after a change and flagging only what the change
*newly* introduces. The `ci-gate` CLI command runs either one ad hoc
before/after pair or every pair declared in a JSON config file, for
unattended use. `examples/ci_gate_example.json` is a runnable, checked-in
example, and `.github/workflows/ci-gate.yml` runs it as a smoke test on
every push/PR.

**Phase 5 -- Terraform modules.** `terraform/athena/` (Glue catalog
database + external Parquet table + Athena workgroup) and
`terraform/bigquery/` (dataset + table, with optional day time
partitioning) each take the same `columns = [{name, type}, ...]` +
optional `partition_column` shape the CLI's `--schema`/
`--partition-column` flags use. Validated with `terraform fmt -check`,
`terraform validate`, and a checked-in `terraform test` suite against a
`mock_provider` (never a real account, never `plan`/`apply` -- enforced
by `.github/workflows/terraform.yml`).

**Phase 6 -- Manual real-engine profile.** `scripts/real_engine_check.py`
is the one explicitly opt-in exception to "this lab never touches a
real engine": given a rule id and an `--engine {athena,bigquery}`
connection profile, it runs that rule's cataloged example query (or a
user-supplied query) against a real, user-configured Athena workgroup
or BigQuery project and prints the live result next to the catalog's
documented behavior. It requires an explicit
`--i-understand-this-costs-money` flag on every run, is never invoked
by any other command in this repo, and never runs in CI. `boto3` and
`google-cloud-bigquery` are optional extras, not base dependencies.

**Also during this phase:** fixed a Terraform 1.9.8 bug that was
failing CI on an already-open pull request -- `terraform test` under
that pinned version does not reliably short-circuit `||` before
evaluating `contains()` with a `null` argument in the
`partition_column` variable validations in both Terraform modules;
rewritten as ternaries (`cond ? true : contains(...)`), which do not
have the bug.

## Test results

- Python test suite: **302 passed**, 0 failed (`pytest`, Python 3.11 and
  3.12 in CI).
- `terraform/athena/`: `terraform fmt -check` clean, `terraform validate`
  succeeds, `terraform test` -- 12 runs passed, 0 failed.
- `terraform/bigquery/`: `terraform fmt -check` clean, `terraform validate`
  succeeds, `terraform test` -- 11 runs passed, 0 failed.
- Both Terraform suites verified against the CI-pinned Terraform 1.9.8
  and a newer local Terraform release.
- README Quick Start re-run verbatim in a clean `git clone` + fresh
  venv + `pip install -e .`; every command's output matches what's
  documented.
- `scripts/real_engine_check.py`: argument parsing, the required
  cost-opt-in guard, unknown-rule-id handling, and the missing-optional-
  dependency error messages all verified by hand; the `boto3` Athena
  code path was also exercised against deliberately invalid credentials
  to confirm it surfaces a clean `ClientError` message instead of a
  traceback. No real AWS or GCP account was available to verify an
  actual successful live query.

## Known limitations

- `diff` only models R001-R005 of the 28 catalog rules; the rest are
  detection-only (`check` flags them, but nothing runs them against an
  engine model).
- The cost model does not account for row-group-level pruning, join
  fan-out, or compression -- see `docs/COST_MODEL.md`.
- `ci-gate` does not read a pull request's diff to find "the queries
  that changed" -- the caller always supplies explicit before/after SQL
  text, directly or via its config file.
- `scripts/real_engine_check.py`'s live-engine code paths were verified
  against invalid credentials, not a real successful Athena or BigQuery
  query, since no live account was available during development.
- The Terraform modules are validated with `fmt`/`validate`/`test`
  against a mocked provider only; they are never applied, by this repo
  or anyone running its CI, so they have not been checked against a real
  Glue catalog or BigQuery dataset.

## Future ideas

- Extend `diff`'s DuckDB engine models to cover more of the catalog --
  the timestamp/timezone rules look the most tractable to model next.
- A `--queries-from-diff` mode for `ci-gate` that extracts changed SQL
  literals from a git diff automatically, instead of requiring the
  caller to supply explicit before/after text.
- A way to keep the cost model's hardcoded per-TB/per-TiB pricing
  constants in sync with each provider's published pricing page instead
  of hand-updating `cost/pricing.py`.
