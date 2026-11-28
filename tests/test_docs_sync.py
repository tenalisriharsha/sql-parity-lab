"""docs/RULE_CATALOG.md is documented as generated from catalog.py and
"do not hand-edit" (see its own header and PROGRESS.md's architecture
section). This guards against the checked-in doc drifting from the
catalog it claims to be generated from.

Imports the generator script's render() function directly (it only
builds a string; it never writes to disk on its own) so this test never
touches the checked-in docs file.
"""

from __future__ import annotations

import importlib.util
import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_render():
    spec = importlib.util.spec_from_file_location(
        "generate_rule_catalog", REPO_ROOT / "scripts" / "generate_rule_catalog.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.render


def test_rule_catalog_doc_matches_generator_output():
    render = _load_render()
    expected = render()
    actual = (REPO_ROOT / "docs" / "RULE_CATALOG.md").read_text(encoding="utf-8")
    assert actual == expected
