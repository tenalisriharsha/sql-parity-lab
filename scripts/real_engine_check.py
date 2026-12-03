#!/usr/bin/env python3
"""Run a catalog rule's example query against a real Athena or BigQuery account.

This is the project's only path to live-engine SQL execution. It is never
invoked by sql-parity-lab itself -- `check`/`diff`/`cost`/`cost-diff`/`ci-gate`
all stay fully local -- and it is never run in CI. It exists so a user with
their own AWS or GCP credentials can verify a specific catalog rule against a
live engine by hand. Running it incurs cost on your account (an Athena query
or a BigQuery job) and assumes a real table already exists there.

Usage:

    python scripts/real_engine_check.py RULE_ID --engine athena \\
        --i-understand-this-costs-money \\
        --athena-database mydb --athena-workgroup my-workgroup

    python scripts/real_engine_check.py RULE_ID --engine bigquery \\
        --i-understand-this-costs-money \\
        --bigquery-project my-gcp-project

By default this runs the rule's own cataloged example query (e.g.
"SELECT a / b FROM t" for R001), which assumes a table literally named `t`
with matching columns already exists in the database/project you point it
at. Pass your own query instead, as a positional SQL argument or via
--file, to check the rule against your own table and schema.

Requires the AWS or GCP client library for the engine you choose -- neither
is a dependency of the sql-parity-lab package itself:

    pip install -e ".[athena]"     # boto3, for --engine athena
    pip install -e ".[bigquery]"   # google-cloud-bigquery, for --engine bigquery
    pip install -e ".[real-engine]"  # both

This script never runs unattended: --i-understand-this-costs-money is
required on every invocation, and nothing else in this repository ever
calls it automatically.
"""

from __future__ import annotations

import argparse
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from sql_parity_lab.catalog import get_rule  # noqa: E402


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run a catalog rule's example query against a real Athena or "
            "BigQuery account and print the live result next to the "
            "catalog's documented behavior, for manual comparison."
        ),
        epilog=(
            "This script is never run unattended or in CI, and nothing else "
            "in sql-parity-lab calls it automatically. --i-understand-this-costs-money "
            "is required on every invocation as an explicit opt-in."
        ),
    )
    parser.add_argument("rule_id", help="Catalog rule id to check, e.g. R001.")
    parser.add_argument(
        "sql",
        nargs="?",
        default=None,
        help=(
            "SQL to run instead of the rule's cataloged example query. "
            "Defaults to the rule's example_sql, which assumes a table "
            "named `t` exists."
        ),
    )
    parser.add_argument("--file", help="Read SQL from this file instead of the positional argument.")
    parser.add_argument(
        "--engine",
        required=True,
        choices=["athena", "bigquery"],
        help="Which live engine to run the query against.",
    )
    parser.add_argument(
        "--i-understand-this-costs-money",
        dest="confirmed",
        action="store_true",
        required=True,
        help=(
            "Required explicit opt-in. Running this script executes a real "
            "query against your AWS or GCP account and may incur cost."
        ),
    )
    parser.add_argument("--athena-database", help="Glue database to run the query against (required for --engine athena).")
    parser.add_argument("--athena-workgroup", help="Athena workgroup to run the query under (required for --engine athena).")
    parser.add_argument(
        "--athena-output-location",
        help=(
            "s3:// URI to write Athena query results to. Optional if the "
            "workgroup has its own default result configuration."
        ),
    )
    parser.add_argument("--region", help="AWS region for --engine athena. Defaults to boto3's normal region resolution.")
    parser.add_argument("--bigquery-project", help="GCP project id to run the query against (required for --engine bigquery).")
    args = parser.parse_args(argv)

    if args.file and args.sql:
        parser.error("pass SQL as either the positional argument or --file, not both")
    if args.engine == "athena" and not (args.athena_database and args.athena_workgroup):
        parser.error("--engine athena requires --athena-database and --athena-workgroup")
    if args.engine == "bigquery" and not args.bigquery_project:
        parser.error("--engine bigquery requires --bigquery-project")
    return args


def resolve_sql(args: argparse.Namespace, default_sql: str) -> str:
    if args.file:
        return pathlib.Path(args.file).read_text().strip()
    if args.sql:
        return args.sql
    return default_sql


def run_athena(sql: str, args: argparse.Namespace) -> list[list[str]]:
    try:
        import boto3
    except ImportError as exc:
        raise SystemExit(
            "boto3 is required for --engine athena. Install it with: pip install -e \".[athena]\""
        ) from exc

    client = boto3.client("athena", region_name=args.region)
    start_kwargs: dict = {
        "QueryString": sql,
        "QueryExecutionContext": {"Database": args.athena_database},
        "WorkGroup": args.athena_workgroup,
    }
    if args.athena_output_location:
        start_kwargs["ResultConfiguration"] = {"OutputLocation": args.athena_output_location}

    execution_id = client.start_query_execution(**start_kwargs)["QueryExecutionId"]

    while True:
        execution = client.get_query_execution(QueryExecutionId=execution_id)["QueryExecution"]
        state = execution["Status"]["State"]
        if state in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(1)

    if state != "SUCCEEDED":
        reason = execution["Status"].get("StateChangeReason", "no reason given")
        raise SystemExit(f"Athena query {state}: {reason}")

    result = client.get_query_results(QueryExecutionId=execution_id)
    rows = result["ResultSet"]["Rows"]
    return [[field.get("VarCharValue", "NULL") for field in row["Data"]] for row in rows]


def run_bigquery(sql: str, args: argparse.Namespace) -> list[list[str]]:
    try:
        from google.cloud import bigquery
    except ImportError as exc:
        raise SystemExit(
            "google-cloud-bigquery is required for --engine bigquery. "
            'Install it with: pip install -e ".[bigquery]"'
        ) from exc

    client = bigquery.Client(project=args.bigquery_project)
    job = client.query(sql)
    rows = list(job.result())
    if not rows:
        return []
    header = list(rows[0].keys())
    return [header] + [[str(value) for value in row.values()] for row in rows]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    try:
        rule = get_rule(args.rule_id)
    except KeyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    sql = resolve_sql(args, rule.example_sql)

    print(f"Rule {rule.id}: {rule.title}")
    print(f"Documented Athena behavior:\n  {rule.athena_behavior}")
    print(f"Documented BigQuery behavior:\n  {rule.bigquery_behavior}")
    print()
    print(f"Running on real {args.engine}:\n  {sql}")
    print()

    try:
        rows = run_athena(sql, args) if args.engine == "athena" else run_bigquery(sql, args)
    except SystemExit as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - surface any live-engine client error as a clean message
        print(f"error: {args.engine} query failed: {exc}", file=sys.stderr)
        return 1

    if not rows:
        print("Live result: (no rows)")
    else:
        print("Live result:")
        for row in rows:
            print("  " + " | ".join(row))

    print()
    print(
        f"Compare the live {args.engine} result above against the documented "
        f"{args.engine} behavior for {rule.id} and confirm they agree by hand."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
