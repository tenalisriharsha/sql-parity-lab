"""Regression test for issue #13.

README.md's Preview section caption claims `sql-parity-lab --help` shows
"the seven commands the CLI exposes", but the CLI registers eight
subcommands (and the screenshot the caption describes lists all eight).
The caption's command count must match the actual number of commands the
CLI exposes.
"""

from __future__ import annotations

import pathlib
import re

from sql_parity_lab.cli import main

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

_WORD_TO_NUMBER = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


def test_readme_preview_caption_command_count_matches_cli():
    actual_command_count = len(main.commands)

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    match = re.search(r"--help\` -- the (\w+) commands the CLI exposes", readme)
    assert match, (
        "README no longer states the '--help -- the N commands the CLI "
        "exposes' caption; update this test if the wording changed"
    )
    claimed_word = match.group(1)
    assert claimed_word in _WORD_TO_NUMBER, (
        f"README's caption uses an unrecognized number word {claimed_word!r}; "
        "update this test's word-to-number mapping"
    )
    claimed_count = _WORD_TO_NUMBER[claimed_word]

    assert claimed_count == actual_command_count, (
        f"README's Preview caption claims the CLI exposes {claimed_word!r} "
        f"({claimed_count}) commands, but it actually exposes "
        f"{actual_command_count}: {sorted(main.commands.keys())}"
    )
