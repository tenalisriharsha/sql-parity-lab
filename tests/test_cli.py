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
from sql_parity_lab.cli import _parse_avg_bytes, _read_sql, main


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def test_help_lists_all_eight_commands(runner: CliRunner):
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    for command in ("rules", "show", "transpile", "check", "diff", "cost", "cost-diff", "ci-gate"):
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


def test_show_unknown_rule_error_is_not_double_quoted(runner: CliRunner):
    result = runner.invoke(main, ["show", "R999"])
    assert result.exit_code == 1
    assert result.output.strip() == "Error: No such rule id: 'R999'"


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


def test_check_keyword_in_sql_comment_is_not_flagged(runner: CliRunner):
    # issue #12: "collate" only appears inside a `--` comment, so `check`
    # must not report R012 or exit nonzero for this query.
    result = runner.invoke(main, ["check", "SELECT a FROM t -- uses collate elsewhere"])
    assert "R012" not in result.output
    assert result.exit_code == 0
    assert "No known parity traps detected." in result.output


def test_check_keyword_in_quoted_identifier_is_not_flagged(runner: CliRunner):
    # issue #12: "timestamp" only appears as a quoted column alias, not as
    # an actual TIMESTAMP type/function, so `check` must not report R006.
    result = runner.invoke(main, ["check", 'SELECT a AS "timestamp" FROM t'])
    assert "R006" not in result.output
    assert result.exit_code == 0
    assert "No known parity traps detected." in result.output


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


def test_diff_detects_divergence_and_exits_nonzero(runner: CliRunner):
    # Known, reproducible int-division divergence (see tests/test_diff.py).
    result = runner.invoke(main, ["diff", "SELECT a / b FROM t", "--schema", "a:int,b:int", "--rows", "3", "--seed", "2"])
    assert result.exit_code == 1
    assert "Candidate rules for this query: R001, R002" in result.output
    assert "row(s) diverged" in result.output


def test_diff_clean_query_exits_zero(runner: CliRunner):
    result = runner.invoke(main, ["diff", "SELECT a FROM t", "--schema", "a:int", "--rows", "3", "--seed", "1"])
    assert result.exit_code == 0
    assert "No candidate rules for this query shape" in result.output
    assert "No divergence" in result.output


def test_diff_both_models_erroring_is_not_a_divergence(runner: CliRunner):
    # Known seed where a generated row has b=0: both models raise.
    result = runner.invoke(main, ["diff", "SELECT a / b FROM t", "--schema", "a:int,b:int", "--rows", "3", "--seed", "7"])
    assert result.exit_code == 0
    assert "the engines agree this query errors" in result.output


def test_diff_is_deterministic_for_same_seed(runner: CliRunner):
    args = ["diff", "SELECT a / b FROM t", "--schema", "a:int,b:int", "--rows", "5", "--seed", "3"]
    first = runner.invoke(main, args)
    second = runner.invoke(main, args)
    assert first.output == second.output
    assert first.exit_code == second.exit_code


def test_diff_from_file(runner: CliRunner, tmp_path):
    sql_file = tmp_path / "q.sql"
    sql_file.write_text("SELECT a / b FROM t", encoding="utf-8")
    result = runner.invoke(
        main, ["diff", "--file", str(sql_file), "--schema", "a:int,b:int", "--rows", "3", "--seed", "2"]
    )
    assert result.exit_code == 1
    assert "R001" in result.output


def test_diff_from_stdin(runner: CliRunner):
    result = runner.invoke(
        main,
        ["diff", "--schema", "a:int,b:int", "--rows", "3", "--seed", "2"],
        input="SELECT a / b FROM t",
    )
    assert result.exit_code == 1
    assert "R001" in result.output


def test_diff_missing_required_schema_option_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["diff", "SELECT a FROM t"])
    assert result.exit_code == 2
    assert "Missing option" in result.output


def test_diff_malformed_schema_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(main, ["diff", "SELECT a FROM t", "--schema", "not-a-schema"])
    assert result.exit_code == 1
    assert "Malformed schema entry" in result.output


def test_diff_unknown_column_type_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(main, ["diff", "SELECT a FROM t", "--schema", "a:decimal"])
    assert result.exit_code == 1
    assert "Unknown column type" in result.output


def test_diff_unparseable_sql_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(main, ["diff", "SELECT FROM FROM FROM", "--schema", "a:int"])
    assert result.exit_code == 1
    assert "Could not parse as athena" in result.output


def test_diff_zero_rows_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(main, ["diff", "SELECT a FROM t", "--schema", "a:int", "--rows", "0"])
    assert result.exit_code == 1
    assert "n_rows must be >= 1" in result.output


def test_diff_invalid_source_choice_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["diff", "SELECT 1", "--schema", "a:int", "--source", "snowflake"])
    assert result.exit_code == 2


def test_diff_source_bigquery_is_accepted(runner: CliRunner):
    result = runner.invoke(
        main, ["diff", "SELECT a / b FROM t", "--schema", "a:int,b:int", "--source", "bigquery", "--rows", "3", "--seed", "2"]
    )
    assert result.exit_code == 1
    assert "R001" in result.output


def test_diff_help_documents_schema_and_exit_behavior(runner: CliRunner):
    result = runner.invoke(main, ["diff", "--help"])
    assert result.exit_code == 0
    assert "--schema" in result.output
    assert "--rows" in result.output
    assert "--seed" in result.output
    assert "--source" in result.output


def test_parse_avg_bytes_none_is_empty():
    assert _parse_avg_bytes(None) == {}


def test_parse_avg_bytes_empty_string_is_empty():
    assert _parse_avg_bytes("") == {}


def test_parse_avg_bytes_parses_multiple_entries():
    assert _parse_avg_bytes("a=10,b=20") == {"a": 10, "b": 20}


def test_parse_avg_bytes_strips_whitespace():
    assert _parse_avg_bytes(" a = 10 , b=20 ") == {"a": 10, "b": 20}


def test_parse_avg_bytes_skips_blank_entries_from_trailing_comma():
    assert _parse_avg_bytes("a=10,") == {"a": 10}


def test_parse_avg_bytes_missing_equals_raises_usage_error():
    with pytest.raises(click.UsageError, match="Malformed --avg-bytes entry"):
        _parse_avg_bytes("a10")


def test_parse_avg_bytes_non_integer_value_raises_usage_error():
    with pytest.raises(click.UsageError, match="Malformed --avg-bytes entry"):
        _parse_avg_bytes("a=ten")


def test_cost_reports_bytes_scanned_and_both_engine_costs(runner: CliRunner):
    result = runner.invoke(main, ["cost", "SELECT a FROM t", "--schema", "a:int,b:int", "--row-count", "1000"])
    assert result.exit_code == 0
    assert "Referenced column(s): a" in result.output
    assert "Estimated bytes scanned: 8,000" in result.output
    assert "Athena:" in result.output
    assert "BigQuery:" in result.output


def test_cost_star_projection_bills_every_column(runner: CliRunner):
    result = runner.invoke(main, ["cost", "SELECT * FROM t", "--schema", "a:int,b:int", "--row-count", "10"])
    assert result.exit_code == 0
    assert "Referenced column(s): a, b" in result.output
    assert "Estimated bytes scanned: 160" in result.output


def test_cost_no_referenced_columns_prints_none_placeholder(runner: CliRunner):
    result = runner.invoke(main, ["cost", "SELECT COUNT(*) FROM t", "--schema", "a:int", "--row-count", "1000000"])
    assert result.exit_code == 0
    assert "Referenced column(s): (none)" in result.output
    assert "Estimated bytes scanned: 0" in result.output


def test_cost_avg_bytes_override_changes_the_estimate(runner: CliRunner):
    result = runner.invoke(
        main, ["cost", "SELECT a FROM t", "--schema", "a:string", "--row-count", "10", "--avg-bytes", "a=1000"]
    )
    assert result.exit_code == 0
    assert "Estimated bytes scanned: 10,000" in result.output


def test_cost_partition_column_reports_pruning_line_and_divides_bytes(runner: CliRunner):
    result = runner.invoke(
        main,
        [
            "cost",
            "SELECT a FROM t WHERE dt = '2024-01-01'",
            "--schema",
            "a:int,dt:string",
            "--row-count",
            "1000",
            "--partition-column",
            "dt",
            "--partitions",
            "10",
        ],
    )
    assert result.exit_code == 0
    assert "Partition pruned: True (partition column: dt, 10 partition(s))" in result.output
    assert "Estimated bytes scanned: 800" in result.output


def test_cost_without_partition_column_omits_pruning_line(runner: CliRunner):
    result = runner.invoke(main, ["cost", "SELECT a FROM t", "--schema", "a:int", "--row-count", "10"])
    assert result.exit_code == 0
    assert "Partition pruned" not in result.output


def test_cost_accepts_bigquery_source(runner: CliRunner):
    result = runner.invoke(
        main, ["cost", "SELECT a FROM t", "--schema", "a:int", "--row-count", "10", "--source", "bigquery"]
    )
    assert result.exit_code == 0
    assert "Referenced column(s): a" in result.output


def test_cost_from_file(runner: CliRunner, tmp_path):
    sql_file = tmp_path / "q.sql"
    sql_file.write_text("SELECT a FROM t", encoding="utf-8")
    result = runner.invoke(main, ["cost", "--file", str(sql_file), "--schema", "a:int", "--row-count", "10"])
    assert result.exit_code == 0
    assert "Referenced column(s): a" in result.output


def test_cost_missing_required_schema_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["cost", "SELECT a FROM t", "--row-count", "10"])
    assert result.exit_code == 2
    assert "Missing option" in result.output


def test_cost_missing_required_row_count_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["cost", "SELECT a FROM t", "--schema", "a:int"])
    assert result.exit_code == 2
    assert "Missing option" in result.output


def test_cost_unparseable_sql_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(main, ["cost", "SELECT FROM FROM FROM", "--schema", "a:int", "--row-count", "10"])
    assert result.exit_code == 1
    assert "Could not parse SQL as athena" in result.output


def test_cost_unknown_avg_bytes_column_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(
        main, ["cost", "SELECT a FROM t", "--schema", "a:int", "--row-count", "10", "--avg-bytes", "zzz=5"]
    )
    assert result.exit_code == 1
    assert "avg_bytes names column(s) not in the table schema" in result.output


def test_cost_malformed_avg_bytes_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(
        main, ["cost", "SELECT a FROM t", "--schema", "a:int", "--row-count", "10", "--avg-bytes", "nope"]
    )
    assert result.exit_code == 2
    assert "Malformed --avg-bytes entry" in result.output


def test_cost_invalid_partition_column_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(
        main,
        ["cost", "SELECT a FROM t", "--schema", "a:int", "--row-count", "10", "--partition-column", "zzz"],
    )
    assert result.exit_code == 1
    assert "is not in the table schema" in result.output


def test_cost_malformed_schema_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(main, ["cost", "SELECT a FROM t", "--schema", "not-a-schema", "--row-count", "10"])
    assert result.exit_code == 1
    assert "Malformed schema entry" in result.output


def test_cost_invalid_source_choice_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(
        main, ["cost", "SELECT a FROM t", "--schema", "a:int", "--row-count", "10", "--source", "snowflake"]
    )
    assert result.exit_code == 2


def test_cost_help_documents_options(runner: CliRunner):
    result = runner.invoke(main, ["cost", "--help"])
    assert result.exit_code == 0
    assert "--schema" in result.output
    assert "--row-count" in result.output
    assert "--avg-bytes" in result.output
    assert "--partition-column" in result.output
    assert "--partitions" in result.output
    assert "--source" in result.output


def test_cost_diff_reports_before_after_and_delta(runner: CliRunner):
    result = runner.invoke(
        main,
        ["cost-diff", "SELECT a FROM t", "SELECT a, b FROM t", "--schema", "a:int,b:int", "--row-count", "1000"],
    )
    assert result.exit_code == 1  # growth with default 0% threshold is a regression
    assert "Before: 8,000 bytes scanned" in result.output
    assert "After:  16,000 bytes scanned" in result.output
    assert "Delta:  +8,000 bytes" in result.output
    assert "Cost regression: bytes scanned grew by more than 0.0%." in result.output


def test_cost_diff_identical_queries_show_no_regression(runner: CliRunner):
    result = runner.invoke(
        main, ["cost-diff", "SELECT a FROM t", "SELECT a FROM t", "--schema", "a:int,b:int", "--row-count", "1000"]
    )
    assert result.exit_code == 0
    assert "Delta:  +0 bytes" in result.output
    assert "No cost regression beyond threshold." in result.output


def test_cost_diff_threshold_suppresses_a_small_regression(runner: CliRunner):
    result = runner.invoke(
        main,
        [
            "cost-diff",
            "SELECT a FROM t",
            "SELECT a, b FROM t",
            "--schema",
            "a:int,b:int",
            "--row-count",
            "1000",
            "--threshold-pct",
            "200",
        ],
    )
    assert result.exit_code == 0  # +100% growth is below a 200% threshold
    assert "No cost regression beyond threshold." in result.output


def test_cost_diff_shrinking_query_is_not_a_regression(runner: CliRunner):
    result = runner.invoke(
        main, ["cost-diff", "SELECT a, b FROM t", "SELECT a FROM t", "--schema", "a:int,b:int", "--row-count", "1000"]
    )
    assert result.exit_code == 0
    assert "Delta:  -8,000 bytes" in result.output


def test_cost_diff_unparseable_before_sql_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(
        main, ["cost-diff", "SELECT FROM FROM FROM", "SELECT a FROM t", "--schema", "a:int", "--row-count", "10"]
    )
    assert result.exit_code == 1
    assert "Could not parse SQL as athena" in result.output


def test_cost_diff_unparseable_after_sql_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(
        main, ["cost-diff", "SELECT a FROM t", "SELECT FROM FROM FROM", "--schema", "a:int", "--row-count", "10"]
    )
    assert result.exit_code == 1
    assert "Could not parse SQL as athena" in result.output


def test_cost_diff_missing_after_sql_argument_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["cost-diff", "SELECT a FROM t", "--schema", "a:int", "--row-count", "10"])
    assert result.exit_code == 2
    assert "Missing argument" in result.output


def test_cost_diff_missing_required_schema_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["cost-diff", "SELECT a FROM t", "SELECT a FROM t", "--row-count", "10"])
    assert result.exit_code == 2
    assert "Missing option" in result.output


def test_cost_diff_accepts_bigquery_source(runner: CliRunner):
    result = runner.invoke(
        main,
        [
            "cost-diff",
            "SELECT a FROM t",
            "SELECT a FROM t",
            "--schema",
            "a:int",
            "--row-count",
            "10",
            "--source",
            "bigquery",
        ],
    )
    assert result.exit_code == 0


def test_cost_diff_help_documents_options(runner: CliRunner):
    result = runner.invoke(main, ["cost-diff", "--help"])
    assert result.exit_code == 0
    assert "--schema" in result.output
    assert "--row-count" in result.output
    assert "--threshold-pct" in result.output
    assert "--source" in result.output


def test_ci_gate_ad_hoc_parity_only_fail(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "SELECT a FROM t", "SELECT a / b FROM t"])
    assert result.exit_code == 1
    assert "newly introduced parity trap(s): R001" in result.output
    assert "engine-model divergence: not checked" in result.output
    assert "cost regression: not checked" in result.output
    assert "verdict: FAIL" in result.output


def test_ci_gate_ad_hoc_parity_only_pass(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "SELECT a FROM t", "SELECT a, b FROM t"])
    assert result.exit_code == 0
    assert "no newly introduced parity traps." in result.output
    assert "verdict: PASS" in result.output


def test_ci_gate_ad_hoc_with_table_flags_all_three_signals(runner: CliRunner):
    # Known, reproducible int-division divergence (seed=2, rows=3; see test_diff.py).
    result = runner.invoke(
        main,
        [
            "ci-gate",
            "SELECT a FROM t",
            "SELECT a / b FROM t",
            "--schema",
            "a:int,b:int",
            "--row-count",
            "1000000",
            "--rows",
            "3",
            "--seed",
            "2",
        ],
    )
    assert result.exit_code == 1
    assert "newly introduced parity trap(s): R001" in result.output
    assert "engine-model divergence: NEWLY introduced" in result.output
    assert "cost regression: yes" in result.output
    assert "verdict: FAIL" in result.output


def test_ci_gate_ad_hoc_with_table_clean_change_passes(runner: CliRunner):
    result = runner.invoke(
        main,
        [
            "ci-gate",
            "SELECT a, b FROM t WHERE dt = '2024-01-01'",
            "SELECT b, a FROM t WHERE dt = '2024-01-01'",
            "--schema",
            "a:int,b:int,dt:string",
            "--row-count",
            "1000000",
        ],
    )
    assert result.exit_code == 0
    assert "engine-model divergence: none." in result.output
    assert "cost regression: no." in result.output
    assert "verdict: PASS" in result.output


def test_ci_gate_config_runs_the_checked_in_example_and_passes(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "--config", "examples/ci_gate_example.json"])
    assert result.exit_code == 0
    assert "== reorder_columns ==" in result.output
    assert "== add_filter ==" in result.output
    assert result.output.count("verdict: PASS") == 2


def test_ci_gate_config_and_positional_sql_are_mutually_exclusive(runner: CliRunner):
    result = runner.invoke(
        main, ["ci-gate", "SELECT a FROM t", "SELECT a FROM t", "--config", "examples/ci_gate_example.json"]
    )
    assert result.exit_code == 2
    assert "mutually exclusive" in result.output


def test_ci_gate_missing_both_positional_and_config_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate"])
    assert result.exit_code == 2
    assert "Provide BEFORE_SQL and AFTER_SQL, or use --config." in result.output


def test_ci_gate_only_before_sql_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "SELECT a FROM t"])
    assert result.exit_code == 2


def test_ci_gate_schema_without_row_count_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "SELECT a FROM t", "SELECT a FROM t", "--schema", "a:int"])
    assert result.exit_code == 2
    assert "--schema and --row-count must be given together" in result.output


def test_ci_gate_malformed_schema_is_a_click_exception(runner: CliRunner):
    result = runner.invoke(
        main, ["ci-gate", "SELECT a FROM t", "SELECT a FROM t", "--schema", "not-a-schema", "--row-count", "10"]
    )
    assert result.exit_code == 1
    assert "Malformed schema entry" in result.output


def test_ci_gate_missing_config_file_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "--config", "/no/such/ci-gate.json"])
    assert result.exit_code == 2


def test_ci_gate_malformed_config_json_is_a_click_exception(runner: CliRunner, tmp_path):
    config_path = tmp_path / "bad.json"
    config_path.write_text("not json", encoding="utf-8")
    result = runner.invoke(main, ["ci-gate", "--config", str(config_path)])
    assert result.exit_code == 1
    assert "invalid JSON" in result.output


def test_ci_gate_config_with_no_queries_is_a_click_exception(runner: CliRunner, tmp_path):
    config_path = tmp_path / "empty.json"
    config_path.write_text('{"tables": {}, "queries": []}', encoding="utf-8")
    result = runner.invoke(main, ["ci-gate", "--config", str(config_path)])
    assert result.exit_code == 1
    assert "no queries declared" in result.output


def test_ci_gate_unparseable_after_sql_records_diff_and_cost_errors(runner: CliRunner):
    result = runner.invoke(
        main,
        [
            "ci-gate",
            "SELECT a FROM t",
            "SELECT FROM FROM FROM",
            "--schema",
            "a:int,b:int",
            "--row-count",
            "1000",
        ],
    )
    assert result.exit_code == 1
    assert "error: diff:" in result.output
    assert "error: cost:" in result.output
    assert "verdict: FAIL" in result.output


def test_ci_gate_bad_avg_bytes_column_is_recorded_as_a_cost_error(runner: CliRunner):
    result = runner.invoke(
        main,
        [
            "ci-gate",
            "SELECT a FROM t",
            "SELECT a, b FROM t",
            "--schema",
            "a:int,b:int",
            "--row-count",
            "1000",
            "--avg-bytes",
            "zzz=5",
        ],
    )
    assert result.exit_code == 1
    assert "error: cost:" in result.output
    assert "zzz" in result.output


def test_ci_gate_invalid_source_choice_is_a_usage_error(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "SELECT 1", "SELECT 1", "--source", "snowflake"])
    assert result.exit_code == 2


def test_ci_gate_source_bigquery_is_accepted(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "SELECT a FROM t", "SELECT a, b FROM t", "--source", "bigquery"])
    assert result.exit_code == 0
    assert "verdict: PASS" in result.output


def test_ci_gate_help_documents_both_invocation_forms(runner: CliRunner):
    result = runner.invoke(main, ["ci-gate", "--help"])
    assert result.exit_code == 0
    assert "--config" in result.output
    assert "--schema" in result.output
    assert "--row-count" in result.output
    assert "--threshold-pct" in result.output
    assert "--source" in result.output
