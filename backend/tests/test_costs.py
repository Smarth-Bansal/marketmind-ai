"""Unit tests for configurable Indian equity delivery transaction costs and slippage."""

from __future__ import annotations

import pytest

from app.quant.costs import calculate_buy_cost_inr, calculate_sell_cost_inr, round_trip_cost_inr
from app.schemas.quant import IndianCostConfigSchema


def test_buy_and_sell_indian_delivery_costs() -> None:
    cfg = IndianCostConfigSchema(
        stt_rate=0.001,
        stamp_duty_buy_rate=0.00015,
        exchange_txn_rate=0.0000325,
        sebi_fee_rate=0.000001,
        brokerage_rate=0.0,
        gst_rate=0.18,
        dp_charge_sell_inr=15.34,
        slippage_bps=5.0,
    )
    notional = 100_000.0

    # Buy: STT (100) + Stamp (15) + Exch (3.25) + SEBI (0.10) + GST 18%*(3.35)=0.603 + Slippage (50)
    expected_buy = 100.0 + 15.0 + 3.25 + 0.10 + (3.35 * 0.18) + 50.0
    assert calculate_buy_cost_inr(notional, cfg) == pytest.approx(expected_buy, rel=1e-9)

    # Sell: STT (100) + Exch (3.25) + SEBI (0.10) + GST 18%*(3.35)=0.603 + DP (15.34) + Slippage (50)
    expected_sell = 100.0 + 3.25 + 0.10 + (3.35 * 0.18) + 15.34 + 50.0
    assert calculate_sell_cost_inr(notional, cfg) == pytest.approx(expected_sell, rel=1e-9)

    assert round_trip_cost_inr(notional, notional, cfg) == pytest.approx(expected_buy + expected_sell, rel=1e-9)


def test_zero_cost_config() -> None:
    cfg = IndianCostConfigSchema(
        stt_rate=0.0,
        stamp_duty_buy_rate=0.0,
        exchange_txn_rate=0.0,
        sebi_fee_rate=0.0,
        brokerage_rate=0.0,
        gst_rate=0.0,
        dp_charge_sell_inr=0.0,
        slippage_bps=0.0,
    )
    assert round_trip_cost_inr(250_000.0, 260_000.0, cfg) == 0.0
