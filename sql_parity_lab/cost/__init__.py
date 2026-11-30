"""The cost model: bytes-scanned and dollar-cost estimation for Athena and BigQuery.

See ``sql_parity_lab.cost.pricing`` for the published per-engine rates,
``sql_parity_lab.cost.estimator`` for how a query and table statistics turn
into an estimated bytes-scanned figure, and ``sql_parity_lab.cost.compare``
for the before/after cost-regression comparator.
"""

from __future__ import annotations

from sql_parity_lab.cost.compare import CostComparison, compare_cost
from sql_parity_lab.cost.estimator import ColumnStats, CostEstimate, TableStats, build_table_stats, estimate_cost
from sql_parity_lab.cost.pricing import athena_cost_usd, bigquery_cost_usd

__all__ = [
    "ColumnStats",
    "CostComparison",
    "CostEstimate",
    "TableStats",
    "athena_cost_usd",
    "bigquery_cost_usd",
    "build_table_stats",
    "compare_cost",
    "estimate_cost",
]
