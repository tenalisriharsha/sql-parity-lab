"""Command-line interface for sql-parity-lab.

Run ``sql-parity-lab --help`` for the full command list once installed, or
``python -m sql_parity_lab --help`` without installing.
"""

from __future__ import annotations

import sys

import click

from sql_parity_lab.catalog import CATEGORIES, RULES, get_rule
from sql_parity_lab.ci_gate import GateQueryResult, load_gate_config, run_gate_config, run_gate_query
from sql_parity_lab.cost.compare import compare_cost
from sql_parity_lab.cost.estimator import build_table_stats, estimate_cost
from sql_parity_lab.detect import detect_rules
from sql_parity_lab.dialects import SUPPORTED_ENGINES, UnsupportedEngineError
from sql_parity_lab.diff import run_diff
from sql_parity_lab.engines.duckdb_engine import ModelError
from sql_parity_lab.gen.schema import parse_schema
from sql_parity_lab.transpile import transpile_sql


def _read_sql(sql: str | None, file: str | None) -> str:
    if file:
        with open(file, encoding="utf-8") as f:
            return f.read()
    if sql:
        return sql
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise click.UsageError("Provide SQL as an argument, with --file, or piped on stdin.")


def _parse_avg_bytes(spec: str | None) -> dict[str, int]:
    if not spec:
        return {}
    overrides: dict[str, int] = {}
    for raw_entry in spec.split(","):
        entry = raw_entry.strip()
        if not entry:
            continue
        if "=" not in entry:
            raise click.UsageError(f"Malformed --avg-bytes entry {entry!r}; expected 'column=bytes'.")
        name, _, value = entry.partition("=")
        name = name.strip()
        try:
            overrides[name] = int(value.strip())
        except ValueError as exc:
            raise click.UsageError(f"Malformed --avg-bytes entry {entry!r}: {exc}") from exc
    return overrides


@click.group()
@click.version_option(package_name="sql-parity-lab")
def main() -> None:
    """sql-parity-lab: find where the same SQL means something different on Athena vs. BigQuery."""


@main.command("rules")
@click.option("--category", type=click.Choice(CATEGORIES), default=None, help="Only show rules in this category.")
def rules_cmd(category: str | None) -> None:
    """List every rule in the catalog."""
    selected = [r for r in RULES if category is None or r.category == category]
    for rule in selected:
        click.echo(f"{rule.id}  [{rule.severity:>6}]  {rule.category:<24}  {rule.title}")
    click.echo(f"\n{len(selected)} rule(s).")


@main.command("show")
@click.argument("rule_id")
def show_cmd(rule_id: str) -> None:
    """Show full detail for a single rule, e.g. `sql-parity-lab show R001`."""
    try:
        rule = get_rule(rule_id.upper())
    except KeyError as exc:
        raise click.ClickException(str(exc.args[0])) from exc

    click.echo(f"{rule.id}: {rule.title}")
    click.echo(f"category: {rule.category}   severity: {rule.severity}")
    click.echo(f"\nThe trap:\n  {rule.trap}")
    click.echo(f"\nAthena (Trino):\n  {rule.athena_behavior}")
    click.echo(f"\nBigQuery:\n  {rule.bigquery_behavior}")
    click.echo(f"\nExample:\n  {rule.example_sql}")
    if rule.notes:
        click.echo(f"\nNote:\n  {rule.notes}")


@main.command("transpile")
@click.argument("sql", required=False)
@click.option("--file", "-f", type=click.Path(exists=True, dir_okay=False), help="Read SQL from a file instead of the argument.")
@click.option("--from", "source_engine", type=click.Choice(SUPPORTED_ENGINES), default="athena", show_default=True)
@click.option("--to", "target_engine", type=click.Choice(SUPPORTED_ENGINES), default="bigquery", show_default=True)
def transpile_cmd(sql: str | None, file: str | None, source_engine: str, target_engine: str) -> None:
    """Transpile a query from one engine's dialect to the other's."""
    query = _read_sql(sql, file)
    result = transpile_sql(query, source_engine, target_engine)
    if not result.ok:
        raise click.ClickException(f"Could not parse as {source_engine}: {result.error}")
    click.echo(result.transpiled_sql)


@main.command("check")
@click.argument("sql", required=False)
@click.option("--file", "-f", type=click.Path(exists=True, dir_okay=False), help="Read SQL from a file instead of the argument.")
@click.option("--engine", type=click.Choice(SUPPORTED_ENGINES), default="athena", show_default=True, help="Dialect to parse the query as.")
def check_cmd(sql: str | None, file: str | None, engine: str) -> None:
    """Flag which catalog rules a query might trip over.

    Exits with status 1 if any rule matched, 0 otherwise, so this command
    can gate a CI step.
    """
    query = _read_sql(sql, file)
    try:
        matches = detect_rules(query, engine)
    except UnsupportedEngineError as exc:
        raise click.ClickException(str(exc)) from exc

    if not matches:
        click.echo("No known parity traps detected.")
        return

    click.echo(f"{len(matches)} potential parity trap(s) detected:\n")
    for match in matches:
        click.echo(f"{match.rule.id} [{match.rule.severity}] {match.rule.title}")
        click.echo(f"  {match.reason}")
        click.echo(f"  see: sql-parity-lab show {match.rule.id}\n")
    sys.exit(1)


@main.command("diff")
@click.argument("sql", required=False)
@click.option("--file", "-f", type=click.Path(exists=True, dir_okay=False), help="Read SQL from a file instead of the argument.")
@click.option(
    "--schema",
    required=True,
    help="Table schema as 'col:type,col:type,...'. Types: int, float, string, timestamp, array_int. The table is always named 't'.",
)
@click.option("--rows", default=20, show_default=True, help="Number of generated rows to test against.")
@click.option("--seed", default=0, show_default=True, help="Seed for the row generator; same seed, same rows.")
@click.option("--source", type=click.Choice(SUPPORTED_ENGINES), default="athena", show_default=True, help="Dialect to parse SQL as before modeling both engines.")
def diff_cmd(sql: str | None, file: str | None, schema: str, rows: int, seed: int, source: str) -> None:
    """Run a query against generated data under local Athena/BigQuery engine models and diff the results.

    Unlike `check`, which flags that a query might trip a rule, `diff`
    actually executes it (on DuckDB, approximating each engine's runtime
    behavior -- see docs/ENGINE_MODELS.md) and shows where the two models'
    results genuinely disagree. Only covers R001-R005 (integer division,
    division by zero, CAST rounding, and ORDER BY NULL defaults); see the
    design doc for why the rest of the catalog isn't modeled this way.

    Exits with status 1 if the two models disagree, 0 otherwise, so this
    command can gate a CI step on its own.
    """
    query = _read_sql(sql, file)
    try:
        table = parse_schema(schema)
        result = run_diff(query, table, n_rows=rows, seed=seed, source_engine=source)
    except (ModelError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc

    if result.applicable_rule_ids:
        click.echo(f"Candidate rules for this query: {', '.join(result.applicable_rule_ids)}")
    else:
        click.echo("No candidate rules for this query shape (R001-R005); the two models will run it identically.")
    click.echo(f"Generated {result.row_count} row(s) for table 't' (schema: {schema}, seed: {seed}).\n")

    if result.athena_error and result.bigquery_error:
        click.echo("Both models raised an error -- the engines agree this query errors:")
        click.echo(f"  athena model:   {result.athena_error}")
        click.echo(f"  bigquery model: {result.bigquery_error}")
    elif result.athena_error or result.bigquery_error:
        click.echo("Only one model raised an error -- this is itself a parity divergence:")
        click.echo(f"  athena model:   {result.athena_error or 'no error'}")
        click.echo(f"  bigquery model: {result.bigquery_error or 'no error'}")
    elif not result.row_diffs:
        click.echo("No divergence: both models returned identical results for every generated row.")
    else:
        click.echo(f"{len(result.row_diffs)} of {result.row_count} row(s) diverged:\n")
        for row_diff in result.row_diffs:
            click.echo(f"  row {row_diff.row_index}: athena={row_diff.athena_row}  bigquery={row_diff.bigquery_row}")

    if result.diverges:
        sys.exit(1)


_SCHEMA_HELP = "Table schema as 'col:type,col:type,...'. Types: int, float, string, timestamp, array_int. The table is always named 't'."
_AVG_BYTES_HELP = "Average on-disk bytes per value for specific columns, as 'col=bytes,...'. Columns not listed use a documented default for their type (see docs/COST_MODEL.md)."


@main.command("cost")
@click.argument("sql", required=False)
@click.option("--file", "-f", type=click.Path(exists=True, dir_okay=False), help="Read SQL from a file instead of the argument.")
@click.option("--schema", required=True, help=_SCHEMA_HELP)
@click.option("--row-count", required=True, type=int, help="Total row count of the real table being modeled.")
@click.option("--avg-bytes", default=None, help=_AVG_BYTES_HELP)
@click.option("--partition-column", default=None, help="Column the table is partitioned on, if any.")
@click.option("--partitions", default=1, show_default=True, help="Number of partitions, used for pruning when --partition-column is set.")
@click.option("--source", type=click.Choice(SUPPORTED_ENGINES), default="athena", show_default=True, help="Dialect to parse SQL as.")
def cost_cmd(
    sql: str | None,
    file: str | None,
    schema: str,
    row_count: int,
    avg_bytes: str | None,
    partition_column: str | None,
    partitions: int,
    source: str,
) -> None:
    """Estimate bytes scanned and dollar cost for a query on both Athena and BigQuery.

    Models column pruning (only referenced columns are billed) and a narrow
    form of partition pruning (an equality predicate on --partition-column).
    See docs/COST_MODEL.md for exactly what is and isn't modeled.
    """
    query = _read_sql(sql, file)
    try:
        table = parse_schema(schema)
        stats = build_table_stats(
            table,
            row_count,
            avg_bytes=_parse_avg_bytes(avg_bytes),
            partition_column=partition_column,
            partition_count=partitions,
        )
        result = estimate_cost(query, stats, source_engine=source)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo(f"Referenced column(s): {', '.join(result.referenced_columns) or '(none)'}")
    if partition_column:
        click.echo(f"Partition pruned: {result.partition_pruned} (partition column: {partition_column}, {partitions} partition(s))")
    click.echo(f"Estimated bytes scanned: {result.bytes_scanned:,}")
    click.echo(f"  Athena:    ${result.athena_usd:.6f}")
    click.echo(f"  BigQuery:  ${result.bigquery_usd:.6f}")


@main.command("cost-diff")
@click.argument("before_sql")
@click.argument("after_sql")
@click.option("--schema", required=True, help=_SCHEMA_HELP)
@click.option("--row-count", required=True, type=int, help="Total row count of the real table being modeled.")
@click.option("--avg-bytes", default=None, help=_AVG_BYTES_HELP)
@click.option("--partition-column", default=None, help="Column the table is partitioned on, if any.")
@click.option("--partitions", default=1, show_default=True, help="Number of partitions, used for pruning when --partition-column is set.")
@click.option("--source", type=click.Choice(SUPPORTED_ENGINES), default="athena", show_default=True, help="Dialect to parse both queries as.")
@click.option("--threshold-pct", default=0.0, show_default=True, help="Fail only if bytes scanned grow by more than this percentage.")
def cost_diff_cmd(
    before_sql: str,
    after_sql: str,
    schema: str,
    row_count: int,
    avg_bytes: str | None,
    partition_column: str | None,
    partitions: int,
    source: str,
    threshold_pct: float,
) -> None:
    """Compare the estimated cost of two versions of a query (e.g. before/after a PR edit).

    Exits with status 1 if bytes scanned grow by more than --threshold-pct,
    0 otherwise, so this command can gate a CI step on a cost regression.
    """
    try:
        table = parse_schema(schema)
        stats = build_table_stats(
            table,
            row_count,
            avg_bytes=_parse_avg_bytes(avg_bytes),
            partition_column=partition_column,
            partition_count=partitions,
        )
        comparison = compare_cost(before_sql, after_sql, stats, source_engine=source)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo(f"Before: {comparison.before.bytes_scanned:,} bytes scanned (athena ${comparison.before.athena_usd:.6f}, bigquery ${comparison.before.bigquery_usd:.6f})")
    click.echo(f"After:  {comparison.after.bytes_scanned:,} bytes scanned (athena ${comparison.after.athena_usd:.6f}, bigquery ${comparison.after.bigquery_usd:.6f})")
    click.echo(f"Delta:  {comparison.bytes_delta:+,} bytes (athena {comparison.athena_usd_delta:+.6f}, bigquery {comparison.bigquery_usd_delta:+.6f})")

    if comparison.is_regression(threshold_pct=threshold_pct):
        click.echo(f"\nCost regression: bytes scanned grew by more than {threshold_pct}%.")
        sys.exit(1)
    click.echo("\nNo cost regression beyond threshold.")


def _echo_gate_result(result: GateQueryResult) -> None:
    click.echo(f"== {result.name} ==")
    for error in result.errors:
        click.echo(f"  error: {error}")
    if result.new_rule_ids:
        click.echo(f"  newly introduced parity trap(s): {', '.join(result.new_rule_ids)}")
    else:
        click.echo("  no newly introduced parity traps.")

    if result.diff_before is None or result.diff_after is None:
        click.echo("  engine-model divergence: not checked (no table/row-count supplied).")
    elif result.newly_diverges:
        click.echo("  engine-model divergence: NEWLY introduced (models agreed before, disagree after).")
    elif result.diff_after.diverges:
        click.echo("  engine-model divergence: present before and after this change (not newly introduced).")
    else:
        click.echo("  engine-model divergence: none.")

    if result.cost is None:
        click.echo("  cost regression: not checked (no table/row-count supplied).")
    else:
        comparison = result.cost
        click.echo(
            f"  cost: {comparison.before.bytes_scanned:,} -> {comparison.after.bytes_scanned:,} bytes scanned "
            f"({comparison.bytes_delta:+,} delta)"
        )
        if result.cost_regression:
            click.echo(f"  cost regression: yes (threshold {result.cost_threshold_pct}%).")
        else:
            click.echo("  cost regression: no.")

    click.echo(f"  verdict: {'PASS' if result.passed else 'FAIL'}\n")


@main.command("ci-gate")
@click.argument("before_sql", required=False)
@click.argument("after_sql", required=False)
@click.option("--config", type=click.Path(exists=True, dir_okay=False), default=None, help="Path to a JSON ci-gate config file declaring one or more before/after query pairs; see docs/CI_GATE.md. Mutually exclusive with the positional SQL arguments.")
@click.option("--schema", default=None, help=_SCHEMA_HELP + " Required for the divergence/cost signals when not using --config.")
@click.option("--row-count", default=None, type=int, help="Total row count of the real table being modeled. Required for the divergence/cost signals when not using --config.")
@click.option("--avg-bytes", default=None, help=_AVG_BYTES_HELP)
@click.option("--partition-column", default=None, help="Column the table is partitioned on, if any.")
@click.option("--partitions", default=1, show_default=True, help="Number of partitions, used for pruning when --partition-column is set.")
@click.option("--rows", default=20, show_default=True, help="Number of generated rows to test against for the divergence signal.")
@click.option("--seed", default=0, show_default=True, help="Seed for the row generator; same seed, same rows.")
@click.option("--source", type=click.Choice(SUPPORTED_ENGINES), default="athena", show_default=True, help="Dialect to parse both queries as.")
@click.option("--threshold-pct", default=0.0, show_default=True, help="Fail only if bytes scanned grow by more than this percentage.")
def ci_gate_cmd(
    before_sql: str | None,
    after_sql: str | None,
    config: str | None,
    schema: str | None,
    row_count: int | None,
    avg_bytes: str | None,
    partition_column: str | None,
    partitions: int,
    rows: int,
    seed: int,
    source: str,
    threshold_pct: float,
) -> None:
    """Gate a change on parity traps, engine-model divergence, and cost regressions, together.

    Combines `check` (parity rules), `diff` (engine-model divergence,
    R001-R005 only), and `cost-diff` (bytes-scanned regression) into one
    verdict per query, comparing BEFORE_SQL against AFTER_SQL and flagging
    only what the change newly introduces -- not a trap, divergence, or
    cost the query already had before the change.

    Two ways to invoke it:

    \b
      sql-parity-lab ci-gate BEFORE_SQL AFTER_SQL --schema "..." --row-count N [...]
      sql-parity-lab ci-gate --config path/to/ci-gate.json

    `--config` runs every query pair declared in the file (the shape meant
    for unattended CI use, since the cost/divergence signals need real
    table statistics this tool cannot discover on its own -- see
    docs/CI_GATE.md) and is mutually exclusive with the positional
    arguments and the other options.

    Exits with status 1 if any query's verdict is FAIL, 0 otherwise, so
    this command can gate a CI step on its own.
    """
    if config:
        if before_sql or after_sql or schema or row_count is not None:
            raise click.UsageError("--config is mutually exclusive with the positional SQL arguments and --schema/--row-count.")
        try:
            gate_config = load_gate_config(config)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        if not gate_config.queries:
            raise click.ClickException(f"{config}: no queries declared.")
        results = run_gate_config(gate_config)
    else:
        if not before_sql or not after_sql:
            raise click.UsageError("Provide BEFORE_SQL and AFTER_SQL, or use --config.")
        if bool(schema) != (row_count is not None):
            raise click.UsageError("--schema and --row-count must be given together (or both omitted for a parity-only check).")
        table = None
        if schema:
            try:
                table = parse_schema(schema)
            except ValueError as exc:
                raise click.ClickException(str(exc)) from exc
        results = [
            run_gate_query(
                name="query",
                before_sql=before_sql,
                after_sql=after_sql,
                table=table,
                row_count=row_count,
                avg_bytes=_parse_avg_bytes(avg_bytes),
                partition_column=partition_column,
                partitions=partitions,
                rows=rows,
                seed=seed,
                source_engine=source,
                threshold_pct=threshold_pct,
            )
        ]

    for result in results:
        _echo_gate_result(result)

    if any(not result.passed for result in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
