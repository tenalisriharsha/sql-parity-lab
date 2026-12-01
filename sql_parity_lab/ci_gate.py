"""The CI gate: combine parity checks and the cost model into one pass/fail per query.

This is the piece Phase 1-3 were building toward: given a query's text
*before* and *after* some change (a PR diff, a migration, a manual edit),
report whether the change newly introduces a parity trap, a genuine
engine-model divergence, or a cost regression -- as opposed to `check`/
`diff`/`cost-diff`, which each look at only one of those three signals on
their own.

"Newly introduced" is the operative word: a query that already tripped
rule R001 before the change is not re-flagged just for existing, the same
way `cost-diff` only flags *growth* in bytes scanned rather than failing
on any nonzero cost. This lets a repo adopt the gate without first having
to fix every pre-existing trap in its query base.

Three signals feed the verdict:

1. **Parity rules** (`detect.detect_rules`): any catalog rule id present
   in `after` but not in `before` is newly introduced.
2. **Engine-model divergence** (`diff.run_diff`): only meaningful if a
   `TableSpec` is available (schema-less queries can't be run against
   generated data), and only covers R001-R005 -- see
   `docs/ENGINE_MODELS.md`. Flagged when `after` diverges and `before`
   does not.
3. **Cost regression** (`cost.compare.compare_cost`): flagged exactly the
   way `cost-diff` already flags it, past `--threshold-pct`.

A query missing real table statistics can't be diffed or costed; this
module still runs the parity check and reports the other two signals as
unavailable (`None`) rather than raising, since the parity signal alone
is a meaningful report on its own.

For unattended use (a GitHub Action with no human to type CLI flags),
`load_gate_config` reads a small JSON file declaring reusable named
tables and a list of before/after query pairs -- see `docs/CI_GATE.md`
for the file format and exactly what's in and out of scope (notably: this
module does not extract "the queries changed in a PR" from a diff on its
own; the caller supplies explicit before/after SQL text).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from sql_parity_lab.cost.compare import CostComparison, compare_cost
from sql_parity_lab.cost.estimator import build_table_stats
from sql_parity_lab.detect import detect_rules
from sql_parity_lab.diff import DiffResult, run_diff
from sql_parity_lab.engines.duckdb_engine import ModelError
from sql_parity_lab.gen.schema import TableSpec, parse_schema


@dataclass(frozen=True)
class TableConfig:
    """A named, reusable table declaration: schema plus the statistics `cost.estimator` needs."""

    name: str
    schema: str
    row_count: int
    avg_bytes: dict[str, int] = field(default_factory=dict)
    partition_column: str | None = None
    partitions: int = 1

    def table_spec(self) -> TableSpec:
        return parse_schema(self.schema)


@dataclass(frozen=True)
class GateQueryConfig:
    """One before/after query pair to run the gate against, plus its own knobs."""

    name: str
    table: str
    before_sql: str
    after_sql: str
    threshold_pct: float = 0.0
    rows: int = 20
    seed: int = 0
    source: str = "athena"


@dataclass(frozen=True)
class GateConfig:
    tables: dict[str, TableConfig]
    queries: tuple[GateQueryConfig, ...]


@dataclass(frozen=True)
class GateQueryResult:
    """The verdict for one query: which of the three signals fired, if any."""

    name: str
    new_rule_ids: tuple[str, ...]
    diff_before: DiffResult | None
    diff_after: DiffResult | None
    cost: CostComparison | None
    cost_threshold_pct: float = 0.0
    errors: tuple[str, ...] = ()

    @property
    def newly_diverges(self) -> bool:
        """True only if `after` diverges under the engine models and `before` did not."""
        if self.diff_before is None or self.diff_after is None:
            return False
        return self.diff_after.diverges and not self.diff_before.diverges

    @property
    def cost_regression(self) -> bool:
        if self.cost is None:
            return False
        return self.cost.is_regression(threshold_pct=self.cost_threshold_pct)

    @property
    def passed(self) -> bool:
        if self.errors:
            return False
        return not self.new_rule_ids and not self.newly_diverges and not self.cost_regression


def run_gate_query(
    *,
    name: str,
    before_sql: str,
    after_sql: str,
    table: TableSpec | None = None,
    row_count: int | None = None,
    avg_bytes: dict[str, int] | None = None,
    partition_column: str | None = None,
    partitions: int = 1,
    rows: int = 20,
    seed: int = 0,
    source_engine: str = "athena",
    threshold_pct: float = 0.0,
) -> GateQueryResult:
    """Run all three gate signals for one before/after query pair.

    `table`/`row_count` are required for the divergence and cost signals;
    without them (e.g. a quick parity-only check) this still runs the
    parity signal and reports the other two as unavailable (`None`) rather
    than raising.
    """
    before_rule_ids = {match.rule.id for match in detect_rules(before_sql, source_engine)}
    after_rule_ids = {match.rule.id for match in detect_rules(after_sql, source_engine)}
    new_rule_ids = tuple(sorted(after_rule_ids - before_rule_ids))

    errors: list[str] = []
    diff_before: DiffResult | None = None
    diff_after: DiffResult | None = None
    cost: CostComparison | None = None

    if table is not None and row_count is not None:
        try:
            diff_before = run_diff(before_sql, table, n_rows=rows, seed=seed, source_engine=source_engine)
            diff_after = run_diff(after_sql, table, n_rows=rows, seed=seed, source_engine=source_engine)
        except ModelError as exc:
            errors.append(f"diff: {exc}")

        try:
            stats = build_table_stats(
                table,
                row_count,
                avg_bytes=avg_bytes or {},
                partition_column=partition_column,
                partition_count=partitions,
            )
            cost = compare_cost(before_sql, after_sql, stats, source_engine=source_engine)
        except ValueError as exc:
            errors.append(f"cost: {exc}")

    return GateQueryResult(
        name=name,
        new_rule_ids=new_rule_ids,
        diff_before=diff_before,
        diff_after=diff_after,
        cost=cost,
        cost_threshold_pct=threshold_pct,
        errors=tuple(errors),
    )


def load_gate_config(path: str | Path) -> GateConfig:
    """Parse a ci-gate JSON config file; see `docs/CI_GATE.md` for the file format.

    Raises :class:`ValueError` with a clear message on malformed JSON, a
    missing required field, or a query referencing an undeclared table.
    """
    raw_path = Path(path)
    try:
        data = json.loads(raw_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{raw_path}: invalid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"{raw_path}: top-level JSON must be an object.")

    tables: dict[str, TableConfig] = {}
    for table_name, table_data in (data.get("tables") or {}).items():
        try:
            tables[table_name] = TableConfig(
                name=table_name,
                schema=table_data["schema"],
                row_count=table_data["row_count"],
                avg_bytes=table_data.get("avg_bytes", {}),
                partition_column=table_data.get("partition_column"),
                partitions=table_data.get("partitions", 1),
            )
        except KeyError as exc:
            raise ValueError(f"{raw_path}: table {table_name!r} is missing required field {exc.args[0]!r}.") from exc

    queries: list[GateQueryConfig] = []
    for entry in data.get("queries") or []:
        try:
            table_ref = entry["table"]
            if table_ref not in tables:
                raise ValueError(f"{raw_path}: query {entry.get('name', '?')!r} references undeclared table {table_ref!r}.")
            queries.append(
                GateQueryConfig(
                    name=entry["name"],
                    table=table_ref,
                    before_sql=entry["before_sql"],
                    after_sql=entry["after_sql"],
                    threshold_pct=entry.get("threshold_pct", 0.0),
                    rows=entry.get("rows", 20),
                    seed=entry.get("seed", 0),
                    source=entry.get("source", "athena"),
                )
            )
        except KeyError as exc:
            raise ValueError(f"{raw_path}: a query entry is missing required field {exc.args[0]!r}.") from exc

    return GateConfig(tables=tables, queries=tuple(queries))


def run_gate_config(config: GateConfig) -> list[GateQueryResult]:
    """Run every query pair declared in `config`, in order."""
    results: list[GateQueryResult] = []
    for query in config.queries:
        table_config = config.tables[query.table]
        results.append(
            run_gate_query(
                name=query.name,
                before_sql=query.before_sql,
                after_sql=query.after_sql,
                table=table_config.table_spec(),
                row_count=table_config.row_count,
                avg_bytes=table_config.avg_bytes,
                partition_column=table_config.partition_column,
                partitions=table_config.partitions,
                rows=query.rows,
                seed=query.seed,
                source_engine=query.source,
                threshold_pct=query.threshold_pct,
            )
        )
    return results


__all__ = [
    "GateConfig",
    "GateQueryConfig",
    "GateQueryResult",
    "TableConfig",
    "load_gate_config",
    "run_gate_config",
    "run_gate_query",
]
