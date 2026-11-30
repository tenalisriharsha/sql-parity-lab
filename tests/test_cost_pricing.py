"""Tests for sql_parity_lab.cost.pricing: the published per-engine
bytes-scanned pricing constants and dollar-cost math (see docs/COST_MODEL.md).
"""

from __future__ import annotations

from sql_parity_lab.cost.pricing import (
    ATHENA_MIN_BILLED_BYTES,
    ATHENA_PRICE_PER_TB_USD,
    BIGQUERY_PRICE_PER_TB_USD,
    BYTES_PER_TB,
    athena_cost_usd,
    bigquery_cost_usd,
)


def test_documented_rate_constants():
    assert ATHENA_PRICE_PER_TB_USD == 5.00
    assert BIGQUERY_PRICE_PER_TB_USD == 6.25
    assert BYTES_PER_TB == 1024**4
    assert ATHENA_MIN_BILLED_BYTES == 10 * 1024**2


def test_athena_cost_at_exactly_one_tb_is_five_dollars():
    assert athena_cost_usd(BYTES_PER_TB) == 5.00


def test_bigquery_cost_at_exactly_one_tib_is_six_twenty_five():
    assert bigquery_cost_usd(BYTES_PER_TB) == 6.25


def test_athena_cost_zero_bytes_applies_ten_mb_minimum():
    expected = (ATHENA_MIN_BILLED_BYTES / BYTES_PER_TB) * ATHENA_PRICE_PER_TB_USD
    assert athena_cost_usd(0) == expected
    assert athena_cost_usd(0) > 0


def test_athena_cost_below_minimum_is_billed_at_the_minimum():
    assert athena_cost_usd(1) == athena_cost_usd(0) == athena_cost_usd(ATHENA_MIN_BILLED_BYTES)


def test_athena_cost_above_minimum_scales_linearly_with_bytes():
    assert athena_cost_usd(2 * BYTES_PER_TB) == 10.00


def test_bigquery_cost_has_no_minimum():
    assert bigquery_cost_usd(0) == 0.0
    assert bigquery_cost_usd(1) > 0.0


def test_bigquery_cost_scales_linearly_with_bytes():
    assert bigquery_cost_usd(2 * BYTES_PER_TB) == 12.50


def test_bigquery_is_more_expensive_than_athena_for_the_same_bytes_above_the_minimum():
    # BigQuery's $6.25/TiB has no minimum-charge discount the way Athena's does,
    # so for a large-enough scan it is strictly pricier per byte.
    bytes_scanned = 10 * BYTES_PER_TB
    assert bigquery_cost_usd(bytes_scanned) > athena_cost_usd(bytes_scanned)
