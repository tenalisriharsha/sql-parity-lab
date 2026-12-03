"""Tests for scripts/real_engine_check.py: the Phase 6 manual real-engine profile.

This script is the project's one explicitly opt-in exception to "never touch a
real account" (see PROGRESS.md and the README's "Manual real-engine profile"
section), so these tests never make a real AWS or GCP call. boto3 and
google-cloud-bigquery are optional extras the dev environment does not
install, so:

- the ImportError guidance paths (run_athena/run_bigquery without the client
  library installed) are exercised for real, against the actual absence of
  those packages in this environment -- nothing mocked there.
- the live-call paths are exercised by installing a fake module into
  sys.modules that reproduces the real client library's shape (the
  boto3.client(...).start_query_execution/get_query_execution/
  get_query_results trio, and bigquery.Client(...).query(...).result() row
  objects with .keys()/.values()), per the project's own rule that mocks are
  only for things outside the project (the cloud SDKs), never for
  sql_parity_lab's own code. main()/parse_args()/resolve_sql()/get_rule() are
  never mocked anywhere in this file.
"""

from __future__ import annotations

import importlib.util
import pathlib
import subprocess
import sys
import types

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "real_engine_check.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("real_engine_check", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def rec():
    return _load_module()


# ---------------------------------------------------------------------------
# parse_args
# ---------------------------------------------------------------------------


def test_parse_args_requires_engine(rec):
    with pytest.raises(SystemExit):
        rec.parse_args(["R001", "--i-understand-this-costs-money"])


def test_parse_args_requires_confirmation_flag(rec):
    with pytest.raises(SystemExit):
        rec.parse_args(
            ["R001", "--engine", "athena", "--athena-database", "db", "--athena-workgroup", "wg"]
        )


def test_parse_args_athena_requires_database_and_workgroup(rec, capsys):
    with pytest.raises(SystemExit):
        rec.parse_args(["R001", "--engine", "athena", "--i-understand-this-costs-money"])
    assert "--athena-database and --athena-workgroup" in capsys.readouterr().err


def test_parse_args_athena_requires_both_not_just_one(rec):
    with pytest.raises(SystemExit):
        rec.parse_args(
            [
                "R001",
                "--engine",
                "athena",
                "--i-understand-this-costs-money",
                "--athena-database",
                "db",
            ]
        )


def test_parse_args_bigquery_requires_project(rec, capsys):
    with pytest.raises(SystemExit):
        rec.parse_args(["R001", "--engine", "bigquery", "--i-understand-this-costs-money"])
    assert "--bigquery-project" in capsys.readouterr().err


def test_parse_args_rejects_both_positional_sql_and_file(rec, tmp_path):
    sql_file = tmp_path / "query.sql"
    sql_file.write_text("SELECT 1")
    with pytest.raises(SystemExit):
        rec.parse_args(
            [
                "R001",
                "SELECT 1",
                "--file",
                str(sql_file),
                "--engine",
                "bigquery",
                "--i-understand-this-costs-money",
                "--bigquery-project",
                "proj",
            ]
        )


def test_parse_args_valid_athena_invocation(rec):
    args = rec.parse_args(
        [
            "R001",
            "--engine",
            "athena",
            "--i-understand-this-costs-money",
            "--athena-database",
            "mydb",
            "--athena-workgroup",
            "my-workgroup",
        ]
    )
    assert args.rule_id == "R001"
    assert args.engine == "athena"
    assert args.confirmed is True
    assert args.athena_database == "mydb"
    assert args.athena_workgroup == "my-workgroup"
    assert args.athena_output_location is None
    assert args.region is None


def test_parse_args_valid_bigquery_invocation(rec):
    args = rec.parse_args(
        [
            "R001",
            "--engine",
            "bigquery",
            "--i-understand-this-costs-money",
            "--bigquery-project",
            "my-gcp-project",
        ]
    )
    assert args.engine == "bigquery"
    assert args.bigquery_project == "my-gcp-project"


def test_parse_args_accepts_custom_sql_positional(rec):
    args = rec.parse_args(
        [
            "R001",
            "SELECT a / b FROM my_table",
            "--engine",
            "athena",
            "--i-understand-this-costs-money",
            "--athena-database",
            "db",
            "--athena-workgroup",
            "wg",
        ]
    )
    assert args.sql == "SELECT a / b FROM my_table"


# ---------------------------------------------------------------------------
# resolve_sql
# ---------------------------------------------------------------------------


def test_resolve_sql_falls_back_to_default(rec):
    args = rec.parse_args(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    assert rec.resolve_sql(args, "SELECT a / b FROM t") == "SELECT a / b FROM t"


def test_resolve_sql_prefers_positional_sql_over_default(rec):
    args = rec.parse_args(
        [
            "R001",
            "SELECT 1",
            "--engine",
            "athena",
            "--i-understand-this-costs-money",
            "--athena-database",
            "db",
            "--athena-workgroup",
            "wg",
        ]
    )
    assert rec.resolve_sql(args, "SELECT a / b FROM t") == "SELECT 1"


def test_resolve_sql_reads_and_strips_file(rec, tmp_path):
    sql_file = tmp_path / "query.sql"
    sql_file.write_text("  SELECT c FROM u\n\n")
    args = rec.parse_args(
        [
            "R001",
            "--file",
            str(sql_file),
            "--engine",
            "athena",
            "--i-understand-this-costs-money",
            "--athena-database",
            "db",
            "--athena-workgroup",
            "wg",
        ]
    )
    assert rec.resolve_sql(args, "SELECT a / b FROM t") == "SELECT c FROM u"


# ---------------------------------------------------------------------------
# run_athena / run_bigquery -- ImportError paths (real: neither optional
# extra is installed in this environment, matching the base CI install).
# ---------------------------------------------------------------------------


def test_run_athena_without_boto3_raises_clean_system_exit(rec):
    assert "boto3" not in sys.modules
    args = rec.parse_args(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    with pytest.raises(SystemExit) as exc_info:
        rec.run_athena("SELECT a / b FROM t", args)
    message = str(exc_info.value)
    assert "boto3" in message
    assert 'pip install -e ".[athena]"' in message


def test_run_bigquery_without_client_library_raises_clean_system_exit(rec):
    assert "google" not in sys.modules
    args = rec.parse_args(
        ["R001", "--engine", "bigquery", "--i-understand-this-costs-money", "--bigquery-project", "proj"]
    )
    with pytest.raises(SystemExit) as exc_info:
        rec.run_bigquery("SELECT a / b FROM t", args)
    message = str(exc_info.value)
    assert "google-cloud-bigquery" in message
    assert 'pip install -e ".[bigquery]"' in message


# ---------------------------------------------------------------------------
# run_athena -- mocked boto3 client reproducing the real Athena API shape.
# ---------------------------------------------------------------------------


class _FakeAthenaClient:
    def __init__(self, states, rows, region_name=None):
        self.region_name = region_name
        self._states = list(states)
        self._rows = rows
        self.start_kwargs = None
        self._poll_calls = 0

    def start_query_execution(self, **kwargs):
        self.start_kwargs = kwargs
        return {"QueryExecutionId": "exec-123"}

    def get_query_execution(self, QueryExecutionId):
        assert QueryExecutionId == "exec-123"
        state = self._states[min(self._poll_calls, len(self._states) - 1)]
        self._poll_calls += 1
        execution = {"Status": {"State": state}}
        if state in ("FAILED", "CANCELLED"):
            execution["Status"]["StateChangeReason"] = "Table not found"
        return {"QueryExecution": execution}

    def get_query_results(self, QueryExecutionId):
        assert QueryExecutionId == "exec-123"
        return {"ResultSet": {"Rows": self._rows}}


def _install_fake_boto3(monkeypatch, client):
    fake_boto3 = types.ModuleType("boto3")
    fake_boto3.client = lambda service_name, region_name=None: client
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    monkeypatch.setattr("time.sleep", lambda seconds: None)


def test_run_athena_success_returns_rows(rec, monkeypatch):
    rows = [
        {"Data": [{"VarCharValue": "_col0"}]},
        {"Data": [{"VarCharValue": "3.5"}]},
    ]
    client = _FakeAthenaClient(states=["SUCCEEDED"], rows=rows)
    _install_fake_boto3(monkeypatch, client)

    args = rec.parse_args(
        [
            "R001",
            "--engine",
            "athena",
            "--i-understand-this-costs-money",
            "--athena-database",
            "mydb",
            "--athena-workgroup",
            "my-workgroup",
            "--athena-output-location",
            "s3://bucket/results/",
            "--region",
            "us-east-1",
        ]
    )
    result = rec.run_athena("SELECT a / b FROM t", args)

    assert result == [["_col0"], ["3.5"]]
    assert client.start_kwargs["QueryString"] == "SELECT a / b FROM t"
    assert client.start_kwargs["QueryExecutionContext"] == {"Database": "mydb"}
    assert client.start_kwargs["WorkGroup"] == "my-workgroup"
    assert client.start_kwargs["ResultConfiguration"] == {"OutputLocation": "s3://bucket/results/"}


def test_run_athena_omits_result_configuration_when_no_output_location(rec, monkeypatch):
    client = _FakeAthenaClient(states=["SUCCEEDED"], rows=[])
    _install_fake_boto3(monkeypatch, client)
    args = rec.parse_args(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    rec.run_athena("SELECT 1", args)
    assert "ResultConfiguration" not in client.start_kwargs


def test_run_athena_polls_until_terminal_state(rec, monkeypatch):
    client = _FakeAthenaClient(states=["QUEUED", "RUNNING", "SUCCEEDED"], rows=[])
    _install_fake_boto3(monkeypatch, client)
    args = rec.parse_args(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    rec.run_athena("SELECT 1", args)
    assert client._poll_calls == 3


def test_run_athena_failed_query_raises_system_exit_with_reason(rec, monkeypatch):
    client = _FakeAthenaClient(states=["FAILED"], rows=[])
    _install_fake_boto3(monkeypatch, client)
    args = rec.parse_args(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    with pytest.raises(SystemExit) as exc_info:
        rec.run_athena("SELECT 1", args)
    message = str(exc_info.value)
    assert "FAILED" in message
    assert "Table not found" in message


def test_run_athena_null_field_defaults_to_null_string(rec, monkeypatch):
    # Athena represents a SQL NULL as a field dict with no VarCharValue key at all.
    rows = [{"Data": [{"VarCharValue": "a"}, {}]}]
    client = _FakeAthenaClient(states=["SUCCEEDED"], rows=rows)
    _install_fake_boto3(monkeypatch, client)
    args = rec.parse_args(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    result = rec.run_athena("SELECT 1", args)
    assert result == [["a", "NULL"]]


# ---------------------------------------------------------------------------
# run_bigquery -- mocked google-cloud-bigquery client.
# ---------------------------------------------------------------------------


class _FakeBQRow:
    def __init__(self, data):
        self._data = data

    def keys(self):
        return list(self._data.keys())

    def values(self):
        return list(self._data.values())


class _FakeBQJob:
    def __init__(self, rows):
        self._rows = rows

    def result(self):
        return self._rows


class _FakeBQClient:
    def __init__(self, rows, project=None):
        self.project = project
        self._rows = rows
        self.last_sql = None

    def query(self, sql):
        self.last_sql = sql
        return _FakeBQJob(self._rows)


def _install_fake_bigquery(monkeypatch, client):
    fake_bigquery = types.ModuleType("google.cloud.bigquery")
    fake_bigquery.Client = lambda project=None: client
    fake_cloud = types.ModuleType("google.cloud")
    fake_cloud.bigquery = fake_bigquery
    fake_google = types.ModuleType("google")
    fake_google.cloud = fake_cloud
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.cloud", fake_cloud)
    monkeypatch.setitem(sys.modules, "google.cloud.bigquery", fake_bigquery)


def test_run_bigquery_success_returns_header_and_rows(rec, monkeypatch):
    rows = [_FakeBQRow({"_col0": 3.5})]
    client = _FakeBQClient(rows=rows)
    _install_fake_bigquery(monkeypatch, client)

    args = rec.parse_args(
        ["R001", "--engine", "bigquery", "--i-understand-this-costs-money", "--bigquery-project", "my-gcp-project"]
    )
    result = rec.run_bigquery("SELECT a / b FROM t", args)

    assert result == [["_col0"], ["3.5"]]
    assert client.last_sql == "SELECT a / b FROM t"


def test_run_bigquery_empty_result_returns_empty_list(rec, monkeypatch):
    client = _FakeBQClient(rows=[])
    _install_fake_bigquery(monkeypatch, client)
    args = rec.parse_args(
        ["R001", "--engine", "bigquery", "--i-understand-this-costs-money", "--bigquery-project", "proj"]
    )
    assert rec.run_bigquery("SELECT 1", args) == []


def test_run_bigquery_multirow_result_stringifies_every_value(rec, monkeypatch):
    rows = [_FakeBQRow({"a": 1, "b": None}), _FakeBQRow({"a": 2, "b": True})]
    client = _FakeBQClient(rows=rows)
    _install_fake_bigquery(monkeypatch, client)
    args = rec.parse_args(
        ["R001", "--engine", "bigquery", "--i-understand-this-costs-money", "--bigquery-project", "proj"]
    )
    result = rec.run_bigquery("SELECT 1", args)
    assert result == [["a", "b"], ["1", "None"], ["2", "True"]]


# ---------------------------------------------------------------------------
# main() -- unknown rule id, and the error-surfacing paths. These mock only
# run_athena/run_bigquery themselves (the project's own thin wrapper around
# the cloud SDK), exercising the real get_rule/resolve_sql/argument-parsing/
# printing code around them.
# ---------------------------------------------------------------------------


def test_main_unknown_rule_id_prints_error_and_returns_1(rec, capsys):
    exit_code = rec.main(
        ["R999", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    assert exit_code == 1
    assert "No such rule id: 'R999'" in capsys.readouterr().err


def test_main_missing_required_flags_exits_nonzero(rec, capsys):
    with pytest.raises(SystemExit) as exc_info:
        rec.main(["R001", "--engine", "athena", "--athena-database", "db", "--athena-workgroup", "wg"])
    assert exc_info.value.code == 2


def test_main_prints_documented_behavior_and_live_result_on_success(rec, monkeypatch, capsys):
    monkeypatch.setattr(rec, "run_athena", lambda sql, args: [["_col0"], ["3.5"]])
    exit_code = rec.main(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Rule R001: Integer division truncates on Athena, always floats on BigQuery" in out
    assert "Trino's `/` on two integer operands performs integer division" in out
    assert "BigQuery's `/` always performs floating-point division" in out
    assert "Running on real athena:\n  SELECT a / b FROM t" in out
    assert "Live result:\n  _col0\n  3.5" in out
    assert "Compare the live athena result above against the documented athena behavior for R001" in out


def test_main_reports_no_rows_distinctly(rec, monkeypatch, capsys):
    monkeypatch.setattr(rec, "run_athena", lambda sql, args: [])
    exit_code = rec.main(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    assert exit_code == 0
    assert "Live result: (no rows)" in capsys.readouterr().out


def test_main_surfaces_engine_system_exit_as_clean_error(rec, monkeypatch, capsys):
    def boom(sql, args):
        raise SystemExit("Athena query FAILED: no reason given")

    monkeypatch.setattr(rec, "run_athena", boom)
    exit_code = rec.main(
        ["R001", "--engine", "athena", "--i-understand-this-costs-money", "--athena-database", "db", "--athena-workgroup", "wg"]
    )
    assert exit_code == 1
    assert "error: Athena query FAILED: no reason given" in capsys.readouterr().err


def test_main_surfaces_unexpected_client_exception_as_clean_error(rec, monkeypatch, capsys):
    def boom(sql, args):
        raise RuntimeError("network unreachable")

    monkeypatch.setattr(rec, "run_bigquery", boom)
    exit_code = rec.main(
        ["R001", "--engine", "bigquery", "--i-understand-this-costs-money", "--bigquery-project", "proj"]
    )
    assert exit_code == 1
    assert "error: bigquery query failed: network unreachable" in capsys.readouterr().err


def test_main_uses_custom_sql_over_cataloged_example(rec, monkeypatch, capsys):
    captured = {}

    def fake_run_athena(sql, args):
        captured["sql"] = sql
        return []

    monkeypatch.setattr(rec, "run_athena", fake_run_athena)
    rec.main(
        [
            "R001",
            "SELECT my_a / my_b FROM my_table",
            "--engine",
            "athena",
            "--i-understand-this-costs-money",
            "--athena-database",
            "db",
            "--athena-workgroup",
            "wg",
        ]
    )
    assert captured["sql"] == "SELECT my_a / my_b FROM my_table"


# ---------------------------------------------------------------------------
# End-to-end: the full main() -> parse_args -> get_rule -> resolve_sql ->
# run_athena/run_bigquery path with none of sql_parity_lab's or the script's
# own code mocked -- only the external boto3/google-cloud-bigquery client
# libraries are faked, per the project's own rule that mocks are reserved
# for things outside the project.
# ---------------------------------------------------------------------------


def test_end_to_end_athena_workflow_real_code_path(rec, monkeypatch, capsys):
    rows = [{"Data": [{"VarCharValue": "_col0"}]}, {"Data": [{"VarCharValue": "3"}]}]
    client = _FakeAthenaClient(states=["SUCCEEDED"], rows=rows)
    _install_fake_boto3(monkeypatch, client)

    exit_code = rec.main(
        [
            "R001",
            "--engine",
            "athena",
            "--i-understand-this-costs-money",
            "--athena-database",
            "mydb",
            "--athena-workgroup",
            "my-workgroup",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert client.start_kwargs["QueryString"] == "SELECT a / b FROM t"
    assert "Live result:\n  _col0\n  3" in out


def test_end_to_end_bigquery_workflow_real_code_path(rec, monkeypatch, capsys):
    client = _FakeBQClient(rows=[_FakeBQRow({"_col0": 3.5})])
    _install_fake_bigquery(monkeypatch, client)

    exit_code = rec.main(
        ["R001", "--engine", "bigquery", "--i-understand-this-costs-money", "--bigquery-project", "my-gcp-project"]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert client.last_sql == "SELECT a / b FROM t"
    assert "Live result:\n  _col0\n  3.5" in out


# ---------------------------------------------------------------------------
# Subprocess-level checks matching the README's documented --help output and
# the "refuses to run without --i-understand-this-costs-money" screenshot.
# ---------------------------------------------------------------------------


def test_cli_help_documents_every_flag():
    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--help"], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0
    for flag in (
        "--engine {athena,bigquery}",
        "--i-understand-this-costs-money",
        "--athena-database",
        "--athena-workgroup",
        "--athena-output-location",
        "--region",
        "--bigquery-project",
        "--file",
    ):
        assert flag in result.stdout


def test_cli_refuses_to_run_without_confirmation_flag():
    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "R001", "--engine", "athena", "--athena-database", "db", "--athena-workgroup", "wg"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 2
    assert "--i-understand-this-costs-money" in result.stderr


def test_cli_unknown_rule_id_exits_1_without_confirmation_bypass():
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "R999",
            "--engine",
            "bigquery",
            "--i-understand-this-costs-money",
            "--bigquery-project",
            "proj",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert "No such rule id: 'R999'" in result.stderr
