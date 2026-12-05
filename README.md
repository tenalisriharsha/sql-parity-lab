# sql-parity-lab

[![CI](https://github.com/tenalisriharsha/sql-parity-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/tenalisriharsha/sql-parity-lab/actions/workflows/ci.yml)
[![terraform](https://github.com/tenalisriharsha/sql-parity-lab/actions/workflows/terraform.yml/badge.svg)](https://github.com/tenalisriharsha/sql-parity-lab/actions/workflows/terraform.yml)

A differential-testing lab for SQL that finds where the **same query
text** quietly means something different on **AWS Athena** (Trino
engine) than it does on **Google BigQuery**.

Two SQL engines that both speak "standard SQL" still disagree on basics:
whether `a / b` over two integers truncates or returns a float, which
end of a sort NULLs land on by default, whether an array starts at
index 0 or 1, how a timestamp's time zone is modeled, which rounding
rule a `CAST` uses. Port a query from one engine to the other without
knowing these differences and you get a result that is wrong, not an
error you'd notice. `sql-parity-lab` is a catalog of those differences
plus tooling built on [sqlglot](https://github.com/tobymao/sqlglot) that
transpiles a query between the two dialects and flags which of those
known traps it might be walking into.

## Quick start

From a checkout of this repository:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

sql-parity-lab rules --category arithmetic
sql-parity-lab show R001
sql-parity-lab check "SELECT a / b, arr[1] FROM t ORDER BY a"
sql-parity-lab transpile "SELECT a / b, arr[1] FROM t ORDER BY a" --from athena --to bigquery
sql-parity-lab diff "SELECT a / b FROM t" --schema "a:int,b:int" --rows 20 --seed 3
sql-parity-lab cost "SELECT a, b FROM t WHERE dt = '2024-01-01'" --schema "a:int,b:int,dt:string" --row-count 1000000 --partition-column dt --partitions 365
sql-parity-lab ci-gate --config examples/ci_gate_example.json
```

## Preview

`sql-parity-lab --help` -- the seven commands the CLI exposes:

![sql-parity-lab --help](docs/screenshots/01-help.png)

`sql-parity-lab rules --category arithmetic` -- listing a slice of the catalog:

![rules --category arithmetic](docs/screenshots/02-rules-list.png)

`sql-parity-lab show R001` -- full detail for one rule, including the
documented behavior on each engine:

![show R001](docs/screenshots/03-show-rule.png)

`sql-parity-lab check` -- the headline feature: flagging every known
trap a query touches, with the reasoning and a pointer back to the
catalog entry (exits non-zero so this can gate CI):

![check with traps detected](docs/screenshots/04-check-traps.png)

`sql-parity-lab check` on a query with nothing to flag:

![check with no traps](docs/screenshots/05-check-clean.png)

`sql-parity-lab transpile` -- rewriting a query from Athena's dialect to
BigQuery's, which fixes the purely syntactic differences (array index,
function names, explicit NULL ordering) but cannot fix a runtime
semantic difference like integer division, which is exactly why `check`
exists alongside it:

![transpile athena to bigquery](docs/screenshots/06-transpile.png)

`sql-parity-lab diff` -- actually running a query against generated test
data under local Athena/BigQuery engine models and catching a real
integer-division divergence:

![diff with a divergence](docs/screenshots/07-diff-divergence.png)

`sql-parity-lab diff` on a query the two models execute identically:

![diff with no divergence](docs/screenshots/08-diff-clean.png)

`sql-parity-lab cost` -- estimating bytes scanned and dollar cost on each
engine, modeling both column pruning and partition pruning:

![cost with column and partition pruning](docs/screenshots/09-cost.png)

`sql-parity-lab cost-diff` -- comparing two versions of a query and
flagging a cost regression (here, dropping a `WHERE` clause and switching
to `SELECT *` scans 4x more bytes):

![cost-diff flagging a regression](docs/screenshots/10-cost-diff-regression.png)

`sql-parity-lab ci-gate --config` -- running every before/after query pair
declared in a config file and passing because neither edit introduces a
new trap, a new divergence, or a cost regression:

![ci-gate config, all queries pass](docs/screenshots/11-ci-gate-config-pass.png)

`sql-parity-lab ci-gate` -- an ad hoc before/after check where the edit
(adding a division) newly introduces a parity trap, a genuine engine-model
divergence, *and* a cost regression, all three at once:

![ci-gate failing on a newly introduced trap, divergence, and cost regression](docs/screenshots/12-ci-gate-fail.png)

`scripts/real_engine_check.py --help` -- the one script in this repo
that can run a query against a real Athena or BigQuery account, and
only when a user runs it directly with their own credentials:

![real_engine_check.py --help](docs/screenshots/13-real-engine-help.png)

`scripts/real_engine_check.py` refusing to run without the required
cost opt-in flag:

![real_engine_check.py refuses to run without --i-understand-this-costs-money](docs/screenshots/14-real-engine-guard.png)

## How it works

1. **The rule catalog** (`sql_parity_lab/catalog.py`, rendered as
   [`docs/RULE_CATALOG.md`](docs/RULE_CATALOG.md)) is the source of
   truth: 28 documented differences between Athena/Trino and BigQuery,
   covering integer vs. float division, NULL ordering defaults,
   timestamp/time-zone handling, date/timestamp parsing and formatting,
   rounding, array indexing, regex dialects, approximate functions,
   DISTINCT/GROUP BY edge cases, and type coercion. Every entry is taken
   from each engine's own reference documentation.
2. **`sql-parity-lab transpile`** uses sqlglot to rewrite a query from
   one engine's dialect into the other's, fixing the differences that
   are purely syntactic (sqlglot already knows, for example, that
   `arr[1]` on Athena is `arr[0]` on BigQuery, and that an
   implicit `NULLS LAST` needs to become explicit when crossing
   engines).
3. **`sql-parity-lab check`** runs a lighter heuristic pass -- a mix of
   sqlglot AST checks and keyword matching -- over a query and reports
   every catalog rule it might be touching, whether or not sqlglot can
   fix it automatically. This is the part that matters most: some of
   these traps (integer division, rounding, timestamp semantics) are
   *runtime* differences that no amount of syntax rewriting can paper
   over.
4. **`sql-parity-lab diff`** goes a step further for the five rules where
   it's actually possible (R001-R005: integer division, division by
   zero, CAST rounding, and the two `ORDER BY` NULL-default rules): it
   generates a small typed table with [Hypothesis](https://hypothesis.readthedocs.io/),
   loads it into an in-memory [DuckDB](https://duckdb.org/) database, and
   runs the query twice -- once rewritten to approximate Athena's runtime
   behavior, once rewritten to approximate BigQuery's -- then reports
   exactly which generated rows produced a different result on each
   model. See [`docs/ENGINE_MODELS.md`](docs/ENGINE_MODELS.md) for the
   design: why only those five rules, and how each rewrite works.
5. **`sql-parity-lab cost`** estimates how many bytes a query would scan
   on each engine -- and what that costs under each engine's published
   on-demand rate -- from declared table statistics (row count, optional
   partitioning), modeling column pruning (only referenced columns are
   billed) and a narrow, documented form of partition pruning.
   **`cost-diff`** compares two versions of a query the same way and can
   gate a CI step on a cost regression. See
   [`docs/COST_MODEL.md`](docs/COST_MODEL.md) for the pricing sources and
   exactly what is and isn't modeled.
6. **`sql-parity-lab ci-gate`** combines all three signals -- `check`,
   `diff`, and `cost-diff` -- into one pass/fail verdict per query,
   comparing a query's text before and after a change and flagging only
   what the change *newly* introduces: a parity rule that didn't match
   before, a genuine engine-model divergence that didn't happen before,
   or bytes scanned growing past a threshold. It can run against one
   ad hoc query pair or, for unattended use, every query declared in a
   JSON config file. See [`docs/CI_GATE.md`](docs/CI_GATE.md) for the
   config format and exactly what it does and doesn't automate (notably:
   it does not extract "the queries that changed" from a PR diff on its
   own -- the caller supplies explicit before/after SQL).
7. **The Terraform modules** (`terraform/athena/`, `terraform/bigquery/`)
   declare the real Athena (Glue catalog table + workgroup) and
   BigQuery (dataset + table) infrastructure that matches a `--schema`
   string, so a user can keep their real tables and the schema they hand
   to `cost`/`diff` in sync by eye. They are validated with `terraform
   fmt`/`validate` and a mocked-provider `terraform test` only -- never
   applied, by this repo or anyone running its CI. See
   [`docs/TERRAFORM.md`](docs/TERRAFORM.md) for both modules' inputs,
   outputs, and type mappings.
8. **`scripts/real_engine_check.py`** is the one explicitly opt-in
   exception to all of the above: it runs a catalog rule's example
   query against a real, user-supplied Athena or BigQuery account, for
   a user who wants to verify a rule by hand. See "Manual real-engine
   profile" below -- it is never invoked by this repository on its own
   and never runs in CI.

### What this is not

**`sql-parity-lab` does not run your query against a real Athena or
BigQuery account.** Every rule in the catalog, every match `check`
reports, and every model `diff` runs comes from the documented,
catalog-encoded behavior of each engine (or, for `diff`, a DuckDB
approximation of it), not from live execution. `check` is a heuristic:
it recognizes syntactic *shapes* (a bare `/`, an unqualified `ORDER BY`,
a call to `APPROX_DISTINCT`) that the catalog says are worth a second
look -- it cannot see a column's declared type, so a match is "go read
this rule and confirm," not proof that the query is broken. `diff` is a
closer approximation for the rules it covers, but DuckDB is still not
Athena or BigQuery; see `docs/ENGINE_MODELS.md` for its known blind spots.
`cost`/`cost-diff` estimate bytes scanned and dollar cost statically, from
declared table statistics -- not by running anything against a real
account or warehouse; see `docs/COST_MODEL.md` for exactly what the
estimate does and doesn't account for. `ci-gate` only combines those same
signals into one verdict; it does not add a fourth source of truth, and it
does not read a pull request's diff to find "the queries that changed" --
the caller always supplies explicit before/after SQL text (directly or via
a config file), per `docs/CI_GATE.md`.

An explicitly opt-in **manual real-engine profile** lets a user with
their own AWS/GCP credentials verify a specific catalog rule against a
live Athena workgroup or BigQuery project -- see "Manual real-engine
profile" below. It is never run unattended or in CI, and nothing else
in this repository invokes it automatically; it only ever runs when a
user runs it themselves, spending their own cloud credentials and
cloud spend on it.

## CLI reference

```
sql-parity-lab rules [--category CATEGORY]
sql-parity-lab show RULE_ID
sql-parity-lab transpile SQL [--file PATH] [--from {athena,bigquery}] [--to {athena,bigquery}]
sql-parity-lab check SQL [--file PATH] [--engine {athena,bigquery}]
sql-parity-lab diff SQL --schema "col:type,..." [--file PATH] [--rows N] [--seed N] [--source {athena,bigquery}]
sql-parity-lab cost SQL --schema "col:type,..." --row-count N [--file PATH] [--avg-bytes "col=bytes,..."] [--partition-column COL] [--partitions N] [--source {athena,bigquery}]
sql-parity-lab cost-diff BEFORE_SQL AFTER_SQL --schema "col:type,..." --row-count N [--avg-bytes "col=bytes,..."] [--partition-column COL] [--partitions N] [--source {athena,bigquery}] [--threshold-pct PCT]
sql-parity-lab ci-gate [BEFORE_SQL AFTER_SQL] [--config PATH] [--schema "col:type,..." --row-count N] [--avg-bytes "col=bytes,..."] [--partition-column COL] [--partitions N] [--rows N] [--seed N] [--source {athena,bigquery}] [--threshold-pct PCT]
```

- `rules` lists every catalog rule (id, severity, category, title);
  `--category` filters to one of the 10 categories in the catalog.
- `show RULE_ID` prints full detail for one rule: the trap, the
  documented behavior on each engine, an example query, and any note.
- `transpile` reads SQL from the argument, `--file`, or stdin, and
  prints the equivalent query in the target dialect, or a clear error
  if the input doesn't parse as the source dialect.
- `check` reads SQL the same way and prints every catalog rule it might
  touch with a one-line reason for the match; it exits `1` if anything
  matched and `0` otherwise, so it can gate a CI step on its own.
- `diff` generates `--rows` rows (default 20; `--seed` makes the
  generated data reproducible) for a table named `t` with the given
  `--schema` (comma-separated `column:type` pairs; types are `int`,
  `float`, `string`, `timestamp`, `array_int`), runs the query under both
  engine models, and prints every row where they disagree. It exits `1`
  on any divergence and `0` otherwise, so it can also gate a CI step.
  Only R001-R005 are modeled (see `docs/ENGINE_MODELS.md`); a query
  outside that shape runs identically on both models and reports no
  divergence.
- `cost` estimates bytes scanned and dollar cost on both engines for a
  table named `t` with `--row-count` total rows and the given `--schema`.
  `--avg-bytes` overrides the default per-type byte-width estimate for
  specific columns; `--partition-column`/`--partitions` model partition
  pruning for a query with a matching equality predicate. See
  `docs/COST_MODEL.md` for exactly what's modeled.
- `cost-diff` runs the same estimate for two versions of a query and
  reports the bytes/dollar delta between them; it exits `1` if bytes
  scanned grew by more than `--threshold-pct` (default `0`, i.e. any
  growth at all) and `0` otherwise, so it can also gate a CI step.
- `ci-gate` combines `check`, `diff`, and `cost-diff` into one verdict
  per query, flagging only what BEFORE_SQL -> AFTER_SQL newly introduces.
  Either pass `BEFORE_SQL AFTER_SQL` directly (plus `--schema`/`--row-count`
  together, or neither, for a parity-only check) or point `--config` at a
  JSON file declaring reusable tables and a batch of before/after query
  pairs (mutually exclusive with the positional arguments); see
  `docs/CI_GATE.md` and [`examples/ci_gate_example.json`](examples/ci_gate_example.json)
  for the config format. Exits `1` if any query's verdict is FAIL and `0`
  otherwise, so it can gate a CI step on its own -- the one meant to wire
  into an actual PR check (see `.github/workflows/ci-gate.yml`).

## Terraform modules

`terraform/athena/` and `terraform/bigquery/` declare the real tables
behind a `--schema` string -- an Athena Glue catalog database/table and
workgroup, or a BigQuery dataset/table -- so a user's real infrastructure
and the schema they hand this lab's CLI can be reviewed side by side.
Both take the same `columns = [{ name, type }, ...]` shape (`type` is one
of the lab's five: `int`, `float`, `string`, `timestamp`, `array_int`)
and an optional `partition_column`:

```hcl
module "orders_table" {
  source = "./terraform/athena"

  database_name          = "sql_parity_lab"
  workgroup_name         = "sql-parity-lab"
  s3_location            = "s3://my-bucket/orders/"
  query_result_location  = "s3://my-bucket/athena-results/"
  columns = [
    { name = "a",  type = "int" },
    { name = "b",  type = "int" },
    { name = "dt", type = "timestamp" },
  ]
  partition_column = "dt"
}
```

Neither module is ever applied by this repository -- only `terraform
fmt`, `terraform validate`, and a mocked-provider `terraform test` run
against them, in `.github/workflows/terraform.yml` and by hand. See
[`docs/TERRAFORM.md`](docs/TERRAFORM.md) for both modules' full inputs,
outputs, and type mappings.

## Manual real-engine profile

Everything above -- `check`, `diff`, `cost`, `cost-diff`, `ci-gate` --
is fully local: a catalog lookup, a heuristic, or a DuckDB
approximation, never a query against a real account. For a user who
has their own AWS or GCP credentials and wants to verify a specific
catalog rule against a *live* Athena workgroup or BigQuery project by
hand, `scripts/real_engine_check.py` runs that rule's example query for
real and prints the result next to the catalog's documented behavior
so you can eyeball agreement yourself.

This script is **never** invoked by `sql-parity-lab` itself and is
**never** run in CI -- it is the one explicitly opt-in exception to
"this lab doesn't touch a real engine," and it only runs when a user
runs it directly, spending their own cloud credentials and cloud spend.
Every invocation requires `--i-understand-this-costs-money` as an
explicit confirmation flag.

```bash
pip install -e ".[athena]"     # boto3, needed for --engine athena
pip install -e ".[bigquery]"   # google-cloud-bigquery, needed for --engine bigquery

python scripts/real_engine_check.py R001 --engine athena \
  --i-understand-this-costs-money \
  --athena-database mydb --athena-workgroup my-workgroup

python scripts/real_engine_check.py R001 --engine bigquery \
  --i-understand-this-costs-money \
  --bigquery-project my-gcp-project
```

By default it runs the rule's own cataloged `example_sql` (e.g.
`SELECT a / b FROM t` for R001), which assumes a table literally named
`t` with matching columns already exists in the database/project you
point it at -- pass your own query instead, as a positional argument or
via `--file`, to check the rule against your own table and schema. See
`python scripts/real_engine_check.py --help` for the full flag
reference, including the Athena-specific (`--athena-database`,
`--athena-workgroup`, `--athena-output-location`, `--region`) and
BigQuery-specific (`--bigquery-project`) options.

## Status

This project is feature-complete: all six phases of the build plan are
done, the Python test suite passes, and both Terraform modules
validate and test cleanly. See [PROGRESS.md](PROGRESS.md) for the full
architecture and the phased build history.

## License

MIT -- see [LICENSE](LICENSE).
