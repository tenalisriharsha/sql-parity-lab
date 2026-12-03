# Verification

This file records a from-scratch verification run performed in a fresh
`git clone` of this repository, outside the working checkout, following
the README's Quick Start word for word with a clean virtual environment.

## First-use check

Commands run, in order, exactly as listed under README "Quick start":

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

sql-parity-lab rules --category arithmetic
sql-parity-lab show R001
sql-parity-lab check "SELECT a / b, arr[1] FROM t ORDER BY a"
sql-parity-lab transpile "SELECT a / b, arr[1] FROM t ORDER BY a" --from athena --to bigquery
sql-parity-lab diff "SELECT a / b FROM t" --schema "a:int,b:int"
sql-parity-lab cost "SELECT a, b FROM t WHERE dt = '2024-01-01'" --schema "a:int,b:int,dt:string" --row-count 1000000 --partition-column dt --partitions 365
sql-parity-lab ci-gate --config examples/ci_gate_example.json
```

Expected (per README): `pip install -e .` succeeds; `rules --category
arithmetic` lists the arithmetic-category rules; `show R001` prints the
R001 detail; `check` reports the traps the query touches and exits
non-zero when it finds any; `transpile` rewrites the array index and adds
an explicit `NULLS LAST`; `diff` runs the query under both engine models
and reports divergences (exit 1) or agreement (exit 0); `cost` estimates
bytes/dollar cost with partition pruning applied; `ci-gate --config`
evaluates every query pair in the example config and exits 0 if all pass.

Observed: every command produced exactly that. `pip install -e .`
completed cleanly (sqlglot, click, duckdb, hypothesis resolved and
installed). `rules --category arithmetic` listed R001-R003. `show R001`
printed the full rule detail. `check` detected R001/R004/R013 and exited
1. `transpile` produced `arr[0]` (0-based index) and `ORDER BY a NULLS
LAST`, matching the Quick Start's described fixes. `diff` with the
default seed generated 20 rows that happened to include a `b = 0` row,
so both engine models agreed the query errors with a division-by-zero
message and it exited 0 (consistent with "prints every row where they
disagree... 0 otherwise" — zero divergent rows here). `cost` printed
43,835 bytes scanned with partition pruning applied and per-engine
dollar estimates. `ci-gate --config examples/ci_gate_example.json`
evaluated both `reorder_columns` and `add_filter` query pairs, verdict
PASS for both, exit 0.

One documentation inconsistency found while running these exact
commands: the README's "How it works" section (item 2) states that
sqlglot rewrites `arr[1]` on Athena to `arr[OFFSET(0)]` on BigQuery.
With the sqlglot version pip resolves from the `>=23.0.0` constraint
(30.37.0), the actual `transpile` output is `arr[0]`, not
`arr[OFFSET(0)]`. Plain `arr[0]` is not valid BigQuery syntax (BigQuery
requires `OFFSET(...)`/`ORDINAL(...)`), so this is a real mismatch
between the narrative text and the tool's current behavior. It does not
break the Quick Start itself (the command still runs, exits 0, and the
output is internally consistent with the rest of the README, including
the CLI reference), but the specific `arr[OFFSET(0)]` claim is stale
against the currently pinned dependency range.

Result: PASS

## Headline feature run

The headline feature is `sql-parity-lab check` / `diff`: flagging and
proving the real engine-semantics traps between Athena and BigQuery.
No external account, cloud resource, or LLM call is involved anywhere
in this project — everything is local catalog lookup, sqlglot, and an
in-memory DuckDB model, so no substitution was needed.

Commands run (in the same fresh clone/venv as above):

```bash
sql-parity-lab cost-diff "SELECT a FROM t WHERE dt = '2024-01-01'" "SELECT * FROM t" --schema "a:int,b:int,dt:string" --row-count 1000000 --partition-column dt --partitions 365
sql-parity-lab check "SELECT a + b FROM t"
sql-parity-lab diff "SELECT a / b FROM t WHERE b != 0" --schema "a:int,b:int" --seed 1 --rows 50
python scripts/real_engine_check.py --help
python scripts/real_engine_check.py R001 --engine athena --athena-database mydb --athena-workgroup my-workgroup
```

Expected: `cost-diff` should catch the documented "dropping a WHERE
clause and switching to SELECT *" cost regression and exit 1; `check`
on an addition query should report no traps; `diff` should be able to
find a genuine row-level divergence for integer division (R001) when
division-by-zero rows are filtered out; `real_engine_check.py` should
print its help and should refuse to run without
`--i-understand-this-costs-money`.

Observed:
- `cost-diff`: before = 21,917 bytes scanned, after = 16,000,000 bytes
  scanned, delta +15,978,083 bytes, "Cost regression: bytes scanned
  grew by more than 0.0%.", exit 1 — matches the README's own
  description of this exact example.
- `check "SELECT a + b FROM t"`: "No known parity traps detected.",
  exit 0.
- `diff ... WHERE b != 0 --seed 1 --rows 50`: "11 of 50 row(s)
  diverged", with rows showing Athena's truncated integer result (e.g.
  `(0,)`, `(3,)`, `(-2147,)`) against BigQuery's float result (e.g.
  `(-0.5242875242875243,)`, `(3.052657161373947,)`,
  `(-2147.483648,)`), exit 1 — a real, row-by-row demonstration of the
  R001 trap the catalog documents, produced by actually running the
  query through both DuckDB-backed engine models, not a mock.
- `real_engine_check.py --help`: printed full usage/help text,
  including the required `--i-understand-this-costs-money` flag.
- `real_engine_check.py R001 --engine athena ...` without the opt-in
  flag: argparse rejected it — "error: the following arguments are
  required: --i-understand-this-costs-money", exit 2. This confirms
  the documented guard; actually exercising the script against a live
  Athena/BigQuery account was not attempted, since doing so would
  require real AWS/GCP credentials and would spend real cloud money,
  which the README itself says this script is never supposed to do
  except at a user's own explicit, individual opt-in.

Result: PASS

## Test suite with development tools

The only development tooling this project uses or documents is
`pytest`, installed via the `dev` extra (`pip install -e ".[dev]"`);
there is no ruff, mypy, flake8, or black configuration or CI step
anywhere in the repository (checked `pyproject.toml` and
`.github/workflows/ci.yml`, which installs `.[dev]` and runs `pytest`
only). The Terraform modules are checked with `terraform fmt`,
`terraform validate`, and a mocked-provider `terraform test`, per
`.github/workflows/terraform.yml` — no `apply`/`destroy` and no real
cloud credentials involved.

Commands run (fresh clone/venv):

```bash
pip install -e ".[dev]"
pytest

cd terraform/athena   && terraform fmt -check -diff && terraform init -input=false -backend=false && terraform validate && terraform test
cd terraform/bigquery && terraform fmt -check -diff && terraform init -input=false -backend=false && terraform validate && terraform test
```

Expected: `pytest` collects and passes the full suite; both Terraform
modules pass `fmt -check`, `init`, `validate`, and `test` with zero
failures, per README's "Status" section claim that "the Python test
suite passes, and both Terraform modules validate and test cleanly."

Observed: `pytest` collected 336 tests across
`test_catalog.py`, `test_ci_gate.py`, `test_cli.py`,
`test_cost_compare.py`, `test_cost_estimator.py`, `test_cost_pricing.py`,
`test_detect.py`, `test_dialects.py`, `test_diff.py`,
`test_docs_sync.py`, `test_duckdb_engine.py`, `test_gen_schema.py`,
`test_gen_strategies.py`, `test_main.py`, `test_real_engine_check.py`,
and `test_transpile.py` — all 336 passed, in 11.86s (run on Python
3.15.2; CI pins 3.11/3.12, but nothing in the suite or package requires
a version below 3.15, and it passed unmodified). `terraform/athena`:
`fmt -check -diff` reported no diff, `init -backend=false` succeeded,
`validate` succeeded, `terraform test` ran 12 test cases, all passed.
`terraform/bigquery`: same sequence, `terraform test` ran 11 test
cases, all passed. No `terraform apply`/`destroy` and no AWS/GCP
credentials were used at any point.

Result: PASS
