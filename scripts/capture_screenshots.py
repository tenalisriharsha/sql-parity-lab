#!/usr/bin/env python3
"""Capture real terminal screenshots of sql-parity-lab commands for the README.

Runs each listed command for real via subprocess, captures its actual
stdout/stderr/exit code, renders that captured text verbatim into a
dark terminal-window HTML template, and screenshots it with Playwright.
Nothing here hand-types or edits command output.

Usage (from an activated venv with the package installed, and
playwright's chromium browser installed):

    python scripts/capture_screenshots.py
"""

from __future__ import annotations

import html
import pathlib
import subprocess
import sys

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "docs" / "screenshots"

TEMPLATE = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body {{
    margin: 0;
    background: #0d1117;
    font-family: 'SF Mono', 'Menlo', 'Consolas', monospace;
  }}
  .window {{
    width: 920px;
    border-radius: 10px;
    overflow: hidden;
    box-shadow: 0 10px 40px rgba(0,0,0,0.5);
    border: 1px solid #30363d;
  }}
  .titlebar {{
    background: #161b22;
    padding: 10px 14px;
    display: flex;
    align-items: center;
    gap: 8px;
    border-bottom: 1px solid #30363d;
  }}
  .dot {{ width: 12px; height: 12px; border-radius: 50%; }}
  .dot.red {{ background: #ff5f56; }}
  .dot.yellow {{ background: #ffbd2e; }}
  .dot.green {{ background: #27c93f; }}
  .title {{
    color: #8b949e;
    font-size: 13px;
    margin-left: 8px;
  }}
  pre {{
    margin: 0;
    padding: 20px 22px;
    color: #c9d1d9;
    font-size: 14.5px;
    line-height: 1.55;
    white-space: pre-wrap;
    word-break: break-word;
  }}
  .prompt {{ color: #7ee787; }}
  .cmd {{ color: #d2a8ff; }}
  .exit-ok {{ color: #7ee787; }}
  .exit-err {{ color: #ff7b72; }}
</style>
</head>
<body>
  <div class="window">
    <div class="titlebar">
      <div class="dot red"></div>
      <div class="dot yellow"></div>
      <div class="dot green"></div>
      <div class="title">{title}</div>
    </div>
    <pre><span class="prompt">$</span> <span class="cmd">{cmd}</span>
{output}{exit_line}</pre>
  </div>
</body>
</html>
"""

MAX_OUTPUT_CHARS = 4000


def run_capture(cmd: list[str], cwd: pathlib.Path) -> tuple[str, int]:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    output = proc.stdout
    if proc.stderr:
        output += proc.stderr
    return output, proc.returncode


def render_html(title: str, display_cmd: str, output: str, returncode: int) -> str:
    if len(output) > MAX_OUTPUT_CHARS:
        output = output[:MAX_OUTPUT_CHARS] + "\n... (output truncated)\n"
    escaped_output = html.escape(output)
    exit_class = "exit-ok" if returncode == 0 else "exit-err"
    exit_line = f'<span class="{exit_class}">[exit {returncode}]</span>'
    return TEMPLATE.format(
        title=html.escape(title),
        cmd=html.escape(display_cmd),
        output=escaped_output,
        exit_line=exit_line,
    )


SHOTS = [
    {
        "name": "01-help",
        "title": "sql-parity-lab --help",
        "cmd": ["sql-parity-lab", "--help"],
    },
    {
        "name": "02-rules-list",
        "title": "sql-parity-lab rules --category arithmetic",
        "cmd": ["sql-parity-lab", "rules", "--category", "arithmetic"],
    },
    {
        "name": "03-show-rule",
        "title": "sql-parity-lab show R001",
        "cmd": ["sql-parity-lab", "show", "R001"],
    },
    {
        "name": "04-check-traps",
        "title": "sql-parity-lab check",
        "cmd": ["sql-parity-lab", "check", "SELECT a / b, arr[1] FROM t ORDER BY a"],
    },
    {
        "name": "05-check-clean",
        "title": "sql-parity-lab check",
        "cmd": ["sql-parity-lab", "check", "SELECT 1"],
    },
    {
        "name": "06-transpile",
        "title": "sql-parity-lab transpile --from athena --to bigquery",
        "cmd": [
            "sql-parity-lab",
            "transpile",
            "SELECT a / b, arr[1], APPROX_DISTINCT(c) FROM t ORDER BY a",
            "--from",
            "athena",
            "--to",
            "bigquery",
        ],
    },
    {
        "name": "07-diff-divergence",
        "title": "sql-parity-lab diff (integer division divergence)",
        "cmd": [
            "sql-parity-lab",
            "diff",
            "SELECT a / b FROM t",
            "--schema",
            "a:int,b:int",
            "--rows",
            "20",
            "--seed",
            "3",
        ],
    },
    {
        "name": "08-diff-clean",
        "title": "sql-parity-lab diff (no divergence)",
        "cmd": [
            "sql-parity-lab",
            "diff",
            "SELECT a FROM t",
            "--schema",
            "a:string",
            "--rows",
            "10",
        ],
    },
    {
        "name": "09-cost",
        "title": "sql-parity-lab cost (column + partition pruning)",
        "cmd": [
            "sql-parity-lab",
            "cost",
            "SELECT a, b FROM t WHERE dt = '2024-01-01' AND b > 1",
            "--schema",
            "a:int,b:int,c:string,dt:string",
            "--row-count",
            "1000000",
            "--partition-column",
            "dt",
            "--partitions",
            "365",
        ],
    },
    {
        "name": "10-cost-diff-regression",
        "title": "sql-parity-lab cost-diff (flagging a regression)",
        "cmd": [
            "sql-parity-lab",
            "cost-diff",
            "SELECT a FROM t",
            "SELECT * FROM t",
            "--schema",
            "a:int,b:int,c:string",
            "--row-count",
            "1000000",
        ],
    },
    {
        "name": "11-ci-gate-config-pass",
        "title": "sql-parity-lab ci-gate --config examples/ci_gate_example.json",
        "cmd": [
            "sql-parity-lab",
            "ci-gate",
            "--config",
            "examples/ci_gate_example.json",
        ],
    },
    {
        "name": "12-ci-gate-fail",
        "title": "sql-parity-lab ci-gate (newly introduced trap + divergence + cost regression)",
        "cmd": [
            "sql-parity-lab",
            "ci-gate",
            "SELECT a FROM t",
            "SELECT a / b FROM t",
            "--schema",
            "x:int,a:int,b:int",
            "--row-count",
            "1000",
            "--rows",
            "30",
            "--seed",
            "1",
        ],
    },
    {
        "name": "13-real-engine-help",
        "title": "scripts/real_engine_check.py --help",
        "cmd": [sys.executable, "scripts/real_engine_check.py", "--help"],
        "display": "python3 scripts/real_engine_check.py --help",
    },
    {
        "name": "14-real-engine-guard",
        "title": "scripts/real_engine_check.py (refuses to run without the cost opt-in)",
        "cmd": [
            sys.executable,
            "scripts/real_engine_check.py",
            "R001",
            "--engine",
            "athena",
            "--athena-database",
            "mydb",
            "--athena-workgroup",
            "my-workgroup",
        ],
        "display": (
            "python3 scripts/real_engine_check.py R001 --engine athena "
            "--athena-database mydb --athena-workgroup my-workgroup"
        ),
    },
]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 980, "height": 50})
        for shot in SHOTS:
            output, returncode = run_capture(shot["cmd"], cwd=ROOT)
            display_cmd = shot.get("display") or " ".join(shot["cmd"])
            page_html = render_html(shot["title"], display_cmd, output, returncode)
            html_path = OUT_DIR / f"{shot['name']}.html"
            html_path.write_text(page_html, encoding="utf-8")
            page.goto(html_path.as_uri())
            window = page.locator(".window")
            png_path = OUT_DIR / f"{shot['name']}.png"
            window.screenshot(path=str(png_path))
            html_path.unlink()
            print(f"wrote {png_path}")
        browser.close()


if __name__ == "__main__":
    main()
