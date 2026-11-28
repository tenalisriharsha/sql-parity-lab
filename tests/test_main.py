"""The README documents `python -m sql_parity_lab` as a way to run the CLI
without installing the package; exercise that entry point as a real
subprocess rather than importing __main__ directly, since the whole
point is the ``python -m`` invocation path.
"""

from __future__ import annotations

import subprocess
import sys

from sql_parity_lab import __version__


def test_python_dash_m_help():
    result = subprocess.run(
        [sys.executable, "-m", "sql_parity_lab", "--help"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0
    assert "rules" in result.stdout
    assert "check" in result.stdout


def test_python_dash_m_runs_check_subcommand():
    result = subprocess.run(
        [sys.executable, "-m", "sql_parity_lab", "check", "SELECT a / b FROM t"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert "R001" in result.stdout


def test_python_dash_m_version_matches_package():
    result = subprocess.run(
        [sys.executable, "-m", "sql_parity_lab", "--version"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0
    assert __version__ in result.stdout
