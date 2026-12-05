"""Regression test for issue #6.

README.md's Quick start block (README.md:21-37) tells a first-time user
to run the `diff` command verbatim, with no `--seed`/`--rows` override.
The Preview section (README.md:72-76) shows that exact query/schema
"catching a real integer-division divergence", but
scripts/capture_screenshots.py:156-168 shows that screenshot was
actually captured with `--seed 3`, not the quick-start defaults
(`--rows 20 --seed 0`, per the CLI reference).

With the documented defaults, Hypothesis deterministically generates a
row with b=0 among the 20 rows for seed 0, so the whole query errors
with "division by zero" on both engine models instead of diverging.
A first-time user who copies the Quick start command verbatim can never
observe the divergence the README's own Preview section presents as
this command's result.

This test extracts the literal `sql-parity-lab diff ...` line from the
Quick start block, runs it through the real CLI exactly as documented,
and asserts it reports a row-level divergence rather than a
division-by-zero error on both engines.
"""

from __future__ import annotations

import pathlib
import re
import shlex

from click.testing import CliRunner

from sql_parity_lab.cli import main

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _quick_start_diff_args() -> list[str]:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    heading_index = readme.index("## Quick start")
    bash_block_match = re.search(r"```bash\n(.*?)```", readme[heading_index:], re.DOTALL)
    assert bash_block_match, "README no longer has a Quick start bash block"
    quick_start_block = bash_block_match.group(1)

    diff_line_match = re.search(r"^sql-parity-lab diff .*$", quick_start_block, re.MULTILINE)
    assert diff_line_match, "Quick start block no longer has a 'sql-parity-lab diff' line"
    diff_line = diff_line_match.group(0)

    args = shlex.split(diff_line)
    assert args[:2] == ["sql-parity-lab", "diff"]
    return args[2:]


def test_quick_start_diff_command_matches_preview_invocation():
    # The Preview section's diff screenshot (README.md:72-76) for this
    # identical query/schema was captured with --seed 3
    # (scripts/capture_screenshots.py:156-168). The Quick start command
    # must use that same seed so a first-time user actually observes
    # the divergence the README documents, instead of a division-by-
    # zero error that the default seed=0 deterministically produces.
    args = _quick_start_diff_args()
    assert "--seed" in args, (
        "Quick start 'diff' command relies on the default seed (0), which "
        "deterministically hits a b=0 row and only ever errors -- it must "
        "pin --seed to the value used for the Preview section's screenshot"
    )
    seed_value = args[args.index("--seed") + 1]
    assert seed_value == "3", (
        f"Quick start 'diff' command uses --seed {seed_value!r}, but the "
        "Preview screenshot for this same query/schema was captured with "
        "--seed 3 (scripts/capture_screenshots.py:156-168); they must match"
    )


def test_quick_start_diff_command_reports_divergence_not_an_error():
    args = _quick_start_diff_args()

    runner = CliRunner()
    result = runner.invoke(main, ["diff", *args])

    # diff_cmd exits 1 when the models disagree (its documented
    # CI-gating behavior) and 0 otherwise -- a bare division-by-zero
    # "both models errored" result is exit 0, since both models agree
    # it errors and there is no divergence, per sql_parity_lab/cli.py.
    assert "Both models raised an error" not in result.output, (
        "Quick start 'diff' command, run verbatim, produced a "
        "division-by-zero error instead of the divergence the README's "
        "Preview section documents for this exact command:\n" + result.output
    )
    assert "diverged" in result.output, (
        "Quick start 'diff' command, run verbatim, did not report any "
        "row-level divergence:\n" + result.output
    )
