"""Published per-engine bytes-scanned pricing, as small documented constants.

Both Athena and BigQuery on-demand pricing bill by bytes scanned/processed
rather than by compute time, so the dollar figures here are a pure function
of a bytes-scanned estimate. Both rates are modeled against the same binary
unit (2**40 bytes), matching how each provider's own pricing examples compute
it in practice, even though AWS's page calls that unit "TB" and Google's
calls it "TiB".
"""

from __future__ import annotations

BYTES_PER_TB = 1024**4

ATHENA_PRICE_PER_TB_USD = 5.00
"""Athena on-demand query pricing: $5.00 per TB of bytes scanned, rounded up
to the nearest MB, with a 10 MB minimum charged per query. Source:
https://aws.amazon.com/athena/pricing/ (on-demand query pricing)."""

ATHENA_MIN_BILLED_BYTES = 10 * 1024**2
"""The 10 MB minimum Athena bills per query, regardless of actual bytes scanned."""

BIGQUERY_PRICE_PER_TB_USD = 6.25
"""BigQuery on-demand analysis pricing: $6.25 per TiB of bytes processed,
after a 1 TiB/month free tier (not modeled here -- this estimator is
per-query, not per-month). Source: https://cloud.google.com/bigquery/pricing
(on-demand analysis pricing)."""


def athena_cost_usd(bytes_scanned: int) -> float:
    """Dollar cost of scanning ``bytes_scanned`` bytes under Athena's on-demand rate.

    Applies the 10 MB per-query minimum.
    """
    billed_bytes = max(bytes_scanned, ATHENA_MIN_BILLED_BYTES)
    return (billed_bytes / BYTES_PER_TB) * ATHENA_PRICE_PER_TB_USD


def bigquery_cost_usd(bytes_scanned: int) -> float:
    """Dollar cost of processing ``bytes_scanned`` bytes under BigQuery's on-demand rate.

    Does not apply the monthly free tier, since that is an account-level
    allowance, not a per-query one.
    """
    return (bytes_scanned / BYTES_PER_TB) * BIGQUERY_PRICE_PER_TB_USD


__all__ = [
    "ATHENA_MIN_BILLED_BYTES",
    "ATHENA_PRICE_PER_TB_USD",
    "BIGQUERY_PRICE_PER_TB_USD",
    "BYTES_PER_TB",
    "athena_cost_usd",
    "bigquery_cost_usd",
]
