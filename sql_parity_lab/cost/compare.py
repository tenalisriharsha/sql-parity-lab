"""Cost-regression comparison between two versions of a query.

Point this at a query's text before and after a change (e.g. a PR diff) and
it reports whether the edit made the query scan more or fewer bytes, and
by how much it costs on each engine -- the building block Phase 4's CI gate
will use to fail a PR that makes a query noticeably more expensive.
"""

from __future__ import annotations

from dataclasses import dataclass

from sql_parity_lab.cost.estimator import CostEstimate, TableStats, estimate_cost


@dataclass(frozen=True)
class CostComparison:
    before: CostEstimate
    after: CostEstimate

    @property
    def bytes_delta(self) -> int:
        return self.after.bytes_scanned - self.before.bytes_scanned

    @property
    def athena_usd_delta(self) -> float:
        return self.after.athena_usd - self.before.athena_usd

    @property
    def bigquery_usd_delta(self) -> float:
        return self.after.bigquery_usd - self.before.bigquery_usd

    def is_regression(self, *, threshold_pct: float = 0.0) -> bool:
        """True if ``after`` scans more than ``threshold_pct``% more bytes than ``before``.

        ``threshold_pct`` is a percentage (``10`` means "more than 10%
        more bytes," not a fraction). A ``before`` estimate of zero bytes
        is treated as a regression whenever ``after`` scans any bytes at
        all, since any percentage growth from zero is undefined.
        """
        if self.before.bytes_scanned == 0:
            return self.after.bytes_scanned > 0
        growth_pct = (self.bytes_delta / self.before.bytes_scanned) * 100
        return growth_pct > threshold_pct


def compare_cost(
    before_sql: str,
    after_sql: str,
    stats: TableStats,
    *,
    source_engine: str = "athena",
) -> CostComparison:
    """Estimate and compare the cost of ``before_sql`` and ``after_sql`` against the same ``stats``.

    Raises :class:`ValueError` if either query doesn't parse as ``source_engine``.
    """
    before = estimate_cost(before_sql, stats, source_engine=source_engine)
    after = estimate_cost(after_sql, stats, source_engine=source_engine)
    return CostComparison(before=before, after=after)


__all__ = ["CostComparison", "compare_cost"]
