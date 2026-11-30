# Cost model: bytes-scanned and dollar-cost estimation

`sql_parity_lab.cost` estimates how many bytes a query would scan on a
columnar engine, and what that costs under each engine's published
on-demand pricing. It is a static estimate from declared table statistics
-- the same shape of estimate a real query planner computes before running
anything -- never a number measured by actually executing the query against
a live account.

## Pricing

Both Athena and BigQuery bill on-demand queries by bytes scanned/processed,
not by compute time. `sql_parity_lab.cost.pricing` hardcodes both published
rates as of this writing:

| Engine | Rate | Minimum | Source |
|--------|------|---------|--------|
| Athena | $5.00 per TB scanned | 10 MB per query | https://aws.amazon.com/athena/pricing/ |
| BigQuery | $6.25 per TiB processed | none (ignoring the 1 TiB/month free tier, which is an account-level allowance, not a per-query one) | https://cloud.google.com/bigquery/pricing |

Both rates are modeled against the same binary unit (2^40 bytes), matching
how each provider's own pricing examples compute it, even though AWS's page
calls that unit "TB" and Google's calls it "TiB". These are published list
prices; a real bill can differ with reserved/flat-rate capacity, regional
pricing variation, or a rate change since this was written.

## What the bytes-scanned estimate models

A query against table statistics (`sql_parity_lab.cost.estimator.TableStats`:
row count, per-column average bytes, and optional partition metadata) goes
through two effects, both genuinely true of how Athena and BigQuery execute
a query against columnar storage:

1. **Column pruning.** Only columns the query actually references --
   anywhere: SELECT list, WHERE, GROUP BY, JOIN condition, ORDER BY -- are
   billed. A bare `SELECT *` (or a qualified `t.*`) is treated as reading
   every column, since the whole row is read in that case. `SELECT COUNT(*)
   FROM t` with no other column reference bills zero column bytes, which
   is directionally right (a columnar engine can often satisfy a plain row
   count from file metadata) though a real engine's own planner ultimately
   decides this based on whether it trusts the stored metadata.
2. **Partition pruning.** If the table declares a `partition_column` and
   the query has a top-level equality predicate (`partition_column =
   <literal>`, not inside an `OR`, not buried inside a function call) the
   estimate scales down by `1 / partition_count`, modeling an even split of
   data across partitions. This is deliberately narrow: a range predicate
   (`dt >= '2024-01-01'`), an `OR`-guarded predicate, or an equality on an
   expression over the partition column (`DATE(dt) = ...`) is **not**
   recognized and is conservatively treated as a full scan. The partition
   column itself is never billed as column data either way -- a Hive/Glue
   partition column lives in the file path, not in the file's bytes, and
   BigQuery's partition column is pruned from metadata the same way.

Average per-value byte widths come from `DEFAULT_AVG_BYTES` unless
overridden with `--avg-bytes`/`avg_bytes=`: INT/FLOAT/TIMESTAMP default to 8
bytes each, matching the fixed-width INT64/DOUBLE/TIMESTAMP physical column
encoding Parquet/ORC actually use. STRING and ARRAY_INT have no single
right answer without real table statistics, so their defaults (16 and 32
bytes respectively) are documented placeholders -- always override them
with real numbers for a table you care about getting an accurate estimate
for.

## What's deliberately not modeled

- **Row-group/file-level pruning from min/max statistics.** A real engine
  can skip a whole Parquet row group or file using its own stored min/max
  stats for a non-partition column (e.g. a sorted timestamp column), not
  just a partition-directory boundary. This estimator has no notion of
  intra-file statistics, so a predicate on a non-partition column never
  reduces the estimate, even where a real engine would prune further.
- **Join fan-out and intermediate result sizes.** The estimate is the bytes
  *read* from the base table(s) referenced in the query, not the bytes
  produced by a join, aggregation, or any other operator. A query joining
  two large tables is only estimated by what it scans from each side.
- **Compressed vs. uncompressed bytes.** `avg_bytes` is meant to represent
  on-disk (compressed, columnar) bytes, since that is what both engines
  actually bill for, but the estimator has no compression model of its
  own -- it is only as accurate as the `avg_bytes` the caller supplies.
- **BigQuery's monthly free tier and Athena's query-result caching.** Both
  are account/session-level effects; this is a per-query estimator.

See `sql_parity_lab.cost.compare` for the before/after cost-regression
comparator built on top of this estimate, and `PROGRESS.md` for how Phase 4's
CI gate is expected to use it alongside `diff.py`.
