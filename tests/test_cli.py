"""End-to-end tests for the sql-parity-lab CLI (sql_parity_lab.cli).

Invoked through click's CliRunner so these exercise the real command
group, option parsing, and the real catalog/detector/transpile modules
underneath -- nothing in sql_parity_lab is mocked.
"""

from __future__ import annotations

import sys

import click
import pytest
from click.testing import CliRunner

from sql_parity_lab import __version__
from sql_parity_lab.cli import _read_sql, main


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def test_help_lists_all_four_commands(runner: CliRunner):
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    for command in ("rules", "show", "transpile", "check"):
        assert command in result.output


def test_version_matches_package_version(runner: CliRunner):
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_rules_lists_all_28_rules(runner: CliRunner):
    result = runner.invoke(main, ["rules"])
    assert result.exit_code == 0
    assert "28 rule(s)." in result.output
    assert "R001" in result.output
    assert "R028" in result.output


def test_rules_category_filter(runner: CliRunner):
    result = runner.invoke(main, ["rules", "--category", "arithmetic"])
    assert result.exit_code == 0
    assert "3 rule(s)." in result.output
    assert "R001" in result.output
    assert "R013" not in result.output  # array_indexing rule, wrong category


def test_rules_invalid_category_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["rules", "--category", "not_a_category"])
    assert result.exit_code == 2


def test_show_known_rule_prints_full_detail(runner: CliRunner):
    result = runner.invoke(main, ["show", "R001"])
    assert result.exit_code == 0
    assert "R001" in result.output
    assert "category: arithmetic" in result.output
    assert "The trap:" in result.output
    assert "Athena (Trino):" in result.output
    assert "BigQuery:" in result.output
    assert "Example:" in result.output
    assert "Note:" in result.output  # R001 has a note


def test_show_lowercases_rule_id_argument(runner: CliRunner):
    result = runner.invoke(main, ["show", "r001"])
    assert result.exit_code == 0
    assert "R001" in result.output


def test_show_unknown_rule_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(main, ["show", "R999"])
    assert result.exit_code == 1
    assert "No such rule id" in result.output


def test_transpile_inline_sql_rewrites_array_index(runner: CliRunner):
    result = runner.invoke(main, ["transpile", "SELECT arr[1] FROM t", "--from", "athena", "--to", "bigquery"])
    assert result.exit_code == 0
    assert "arr[0]" in result.output


def test_transpile_from_file(runner: CliRunner, tmp_path):
    sql_file = tmp_path / "q.sql"
    sql_file.write_text("SELECT arr[1] FROM t", encoding="utf-8")
    result = runner.invoke(main, ["transpile", "--file", str(sql_file), "--from", "athena", "--to", "bigquery"])
    assert result.exit_code == 0
    assert "arr[0]" in result.output


def test_transpile_from_stdin(runner: CliRunner):
    result = runner.invoke(
        main, ["transpile", "--from", "athena", "--to", "bigquery"], input="SELECT arr[1] FROM t"
    )
    assert result.exit_code == 0
    assert "arr[0]" in result.output


def test_transpile_missing_file_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["transpile", "--file", "/no/such/file.sql"])
    assert result.exit_code == 2


def test_transpile_unparseable_sql_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(main, ["transpile", "SELECT FROM FROM FROM"])
    assert result.exit_code == 1
    assert "Could not parse as athena" in result.output


def test_transpile_defaults_are_athena_to_bigquery(runner: CliRunner):
    result = runner.invoke(main, ["transpile", "SELECT arr[1] FROM t"])
    assert result.exit_code == 0
    assert "arr[0]" in result.output


def test_check_detects_traps_and_exits_nonzero(runner: CliRunner):
    result = runner.invoke(main, ["check", "SELECT a / b, arr[1] FROM t ORDER BY a"])
    assert result.exit_code == 1
    assert "potential parity trap(s) detected" in result.output
    assert "R001" in result.output
    assert "R004" in result.output
    assert "R013" in result.output
    assert "sql-parity-lab show R001" in result.output


def test_check_clean_query_exits_zero(runner: CliRunner):
    result = runner.invoke(main, ["check", "SELECT a, b FROM t"])
    assert result.exit_code == 0
    assert "No known parity traps detected." in result.output


def test_check_from_file(runner: CliRunner, tmp_path):
    sql_file = tmp_path / "q.sql"
    sql_file.write_text("SELECT a / b FROM t", encoding="utf-8")
    result = runner.invoke(main, ["check", "--file", str(sql_file)])
    assert result.exit_code == 1
    assert "R001" in result.output


def test_check_invalid_engine_choice_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["check", "SELECT 1", "--engine", "snowflake"])
    assert result.exit_code == 2


def test_check_engine_option_accepts_bigquery(runner: CliRunner):
    result = runner.invoke(main, ["check", "SELECT a / b FROM t", "--engine", "bigquery"])
    assert result.exit_code == 1
    assert "R001" in result.output


def test_read_sql_prefers_sql_argument_over_stdin(monkeypatch):
    assert _read_sql("SELECT 1", None) == "SELECT 1"


def test_read_sql_prefers_file_over_sql_argument(tmp_path):
    sql_file = tmp_path / "q.sql"
    sql_file.write_text("SELECT 2", encoding="utf-8")
    assert _read_sql("SELECT 1", str(sql_file)) == "SELECT 2"


def test_read_sql_raises_usage_error_with_no_sql_file_or_stdin(monkeypatch):
    class _TtyStdin:
        def isatty(self) -> bool:
            return True

        def read(self) -> str:  # pragma: no cover - should not be reached
            raise AssertionError("should not read stdin when it's a tty")

    monkeypatch.setattr(sys, "stdin", _TtyStdin())
    with pytest.raises(click.UsageError):
        _read_sql(None, None)
