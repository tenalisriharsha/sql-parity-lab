# The CI gate: combining parity, divergence, and cost into one verdict

`sql_parity_lab.ci_gate` (CLI: `sql-parity-lab ci-gate`) is Phase 4: it
runs the detector (`check`), the engine-model differential runner
(`diff`), and the cost-regression comparator (`cost-diff`) together
against a query's *before* and *after* text, and reports a single
pass/fail verdict per query -- the thing a PR check actually wants,
rather than three separate commands a human has to run and reconcile by
hand.

## What "before" and "after" mean here

`ci-gate` always compares two full copies of a query's text, the same
way `cost-diff` already does. **It does not extract "the queries that
changed in this PR" from a diff on its own** -- there is no SQL-aware
diffing of a pull request's changed files built into this tool. A repo
that wants unattended PR gating supplies the before/after text itself,
typically by keeping a small set of queries it cares about (a dashboard
query, a scheduled job, an ETL step) in a config file and updating the
`after_sql` field as part of the same PR that changes the real query --
see [Config file format](#config-file-format) below.

## The three signals, and what "newly introduced" means

Given `before_sql` and `after_sql`:

1. **Parity rules** (`detect.detect_rules`): every catalog rule id
   present in `after` but absent in `before` is newly introduced. A rule
   that already matched `before` is not re-flagged -- a repo can adopt
   the gate without first clearing every pre-existing match.
2. **Engine-model divergence** (`diff.run_diff`): flagged only when
   `after` diverges under the Athena/BigQuery DuckDB models and `before`
   does not. Like `diff` itself, this only covers R001-R005 (integer
   division, division by zero, CAST rounding, `ORDER BY` NULL defaults
   -- see `docs/ENGINE_MODELS.md`); a query outside that shape never
   trips this signal either way. Requires a table schema and row count,
   since the models run against Hypothesis-generated data.
3. **Cost regression** (`cost.compare.compare_cost`): flagged exactly
   the way `cost-diff` flags it -- bytes scanned growing by more than
   `threshold_pct`. Also requires a table schema, row count, and
   (per `docs/COST_MODEL.md`) ideally real `avg_bytes`/partition
   numbers for an accurate estimate.

A query checked without a schema/row-count only gets the parity signal;
the other two report as "not checked" rather than erroring, since a
parity-only check is still useful (e.g. for a query with no real table
to model yet).

The overall verdict for a query is `FAIL` if any of the three signals
fires, or if either `diff`/`cost` raised an error (e.g. a malformed
`avg_bytes` override); `PASS` otherwise. `sql-parity-lab ci-gate` exits
`1` if any query's verdict is `FAIL`, `0` otherwise.

## Two ways to invoke it

```bash
# Ad hoc: one query pair, flags on the CLI (mirrors cost-diff).
sql-parity-lab ci-gate "SELECT a FROM t" "SELECT a / b FROM t" \
  --schema "a:int,b:int" --row-count 1000000

# Config-driven: every query pair declared in a file (the shape meant
# for an unattended GitHub Action).
sql-parity-lab ci-gate --config path/to/ci-gate.json
```

The two forms are mutually exclusive. The ad hoc form also works with no
`--schema`/`--row-count` at all for a parity-only check.

## Config file format

A JSON file with two top-level keys:

```json
{
  "tables": {
    "orders": {
      "schema": "a:int,b:int,dt:string",
      "row_count": 1000000,
      "avg_bytes": {"dt": 12},
      "partition_column": "dt",
      "partitions": 365
    }
  },
  "queries": [
    {
      "name": "daily_totals",
      "table": "orders",
      "before_sql": "SELECT a, b FROM t WHERE dt = '2024-01-01'",
      "after_sql": "SELECT b, a FROM t WHERE dt = '2024-01-01' AND a > 0",
      "threshold_pct": 10,
      "rows": 20,
      "seed": 0,
      "source": "athena"
    }
  ]
}
```

`tables` declares reusable named tables -- the same fields `cost`/`diff`
take on the CLI (`schema`, `row_count` required; `avg_bytes`,
`partition_column`, `partitions` optional). `queries` lists the
before/after pairs to gate; each names a `table` from the `tables` map,
plus `before_sql`/`after_sql`. `threshold_pct` (default `0`), `rows`
(default `20`), `seed` (default `0`), and `source` (default
`"athena"`) are all optional per-query overrides. See
[`examples/ci_gate_example.json`](../examples/ci_gate_example.json) for a
complete, runnable example (`sql-parity-lab ci-gate --config
examples/ci_gate_example.json` passes as checked in).

## The GitHub Action

`.github/workflows/ci-gate.yml` runs `sql-parity-lab ci-gate --config
examples/ci_gate_example.json` on every push/PR as a smoke test that the
command and the example config both still work end to end -- it is a
demonstration, not a gate on this repository's own (non-SQL) source
changes. A repo adopting `sql-parity-lab` for its own queries should copy
the workflow, point `--config` at its own config file, and update that
file's `after_sql` fields as part of the same PRs that change the real
queries it declares.

## What's deliberately not modeled

- **No automatic PR-diff extraction.** See above -- the caller always
  supplies explicit before/after SQL text.
- **No table-statistics discovery.** Same limitation as `cost`/`cost-diff`
  (see `docs/COST_MODEL.md`): `ci-gate` cannot connect to a real Glue
  catalog, BigQuery `INFORMATION_SCHEMA`, or any other live metadata
  source to fill in `row_count`/`avg_bytes` on its own. A config file (or
  CLI flags) always supplies them by hand.
- **No rule-severity weighting.** Any newly introduced rule id fails the
  gate the same way regardless of the catalog's `severity` field; a repo
  that wants to allow, say, only `low`-severity rules through would need
  to post-filter `GateQueryResult.new_rule_ids` itself (the Python API
  in `sql_parity_lab.ci_gate` is importable for exactly this kind of
  customization).
