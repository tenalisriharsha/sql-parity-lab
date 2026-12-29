"""Regression test for issue #11.

pyproject.toml declares `sqlglot>=23.0.0` with no upper bound. sqlglot's
30.41.0 release changed how it transpiles a bare array index (`arr[1]`)
from Athena to BigQuery: it stopped rewriting it to `arr[0]`, the
behavior every other test, the README, and docs/RULE_CATALOG.md assume.
Because the dependency is unbounded and there is no lockfile, a fresh
`pip install -e .` can silently resolve 30.41.0 and break that
documented, tested behavior. The dependency spec must exclude it.
"""

from __future__ import annotations

import pathlib
import tomllib

from packaging.requirements import Requirement

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

# The sqlglot release that stopped rewriting `arr[1]` -> `arr[0]` when
# transpiling Athena -> BigQuery (confirmed directly against PyPI builds
# 30.37.0-30.40.0, which all still rewrite it, vs. 30.41.0, which does not).
BROKEN_SQLGLOT_VERSION = "30.41.0"


def _sqlglot_requirement() -> Requirement:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = data["project"]["dependencies"]
    requirements = [Requirement(dep) for dep in dependencies]
    matches = [req for req in requirements if req.name == "sqlglot"]
    assert matches, "pyproject.toml no longer lists sqlglot as a direct dependency"
    return matches[0]


def test_sqlglot_dependency_excludes_the_version_that_broke_array_index_transpile():
    requirement = _sqlglot_requirement()
    assert not requirement.specifier.contains(BROKEN_SQLGLOT_VERSION), (
        f"pyproject.toml's sqlglot dependency ({requirement.specifier}) still allows "
        f"{BROKEN_SQLGLOT_VERSION}, which transpiles 'SELECT arr[1] FROM t' from athena "
        "to bigquery as 'arr[1]' unchanged instead of the documented 'arr[0]'"
    )


def test_sqlglot_dependency_has_an_upper_bound():
    requirement = _sqlglot_requirement()
    upper_bound_operators = {"<", "<=", "==", "~="}
    assert any(spec.operator in upper_bound_operators for spec in requirement.specifier), (
        f"pyproject.toml's sqlglot dependency ({requirement.specifier}) has no upper bound, "
        "so a fresh install is not reproducible and can resolve an untested sqlglot release"
    )


def test_sqlglot_dependency_still_allows_a_known_good_version():
    requirement = _sqlglot_requirement()
    assert requirement.specifier.contains("23.0.0"), (
        f"pyproject.toml's sqlglot dependency ({requirement.specifier}) excludes 23.0.0, "
        "the previously supported minimum -- narrow the upper bound only, don't raise the floor"
    )
