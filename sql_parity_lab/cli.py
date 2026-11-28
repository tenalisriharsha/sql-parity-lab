"""Command-line interface for sql-parity-lab.

Run ``sql-parity-lab --help`` for the full command list once installed, or
``python -m sql_parity_lab --help`` without installing.
"""

from __future__ import annotations

import sys

import click

from sql_parity_lab.catalog import CATEGORIES, RULES, get_rule
from sql_parity_lab.detect import detect_rules
from sql_parity_lab.dialects import SUPPORTED_ENGINES, UnsupportedEngineError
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
        raise click.ClickException(str(exc)) from exc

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


if __name__ == "__main__":
    main()
