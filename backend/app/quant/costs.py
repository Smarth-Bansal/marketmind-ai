"""Configurable Indian equity delivery transaction cost and slippage calculator."""

from __future__ import annotations

from app.schemas.quant import IndianCostConfigSchema


def calculate_buy_cost_inr(notional: float, cfg: IndianCostConfigSchema) -> float:
    """
    Buy-side Indian equity delivery charges + slippage:
    - STT (0.1% default)
    - Stamp duty (0.015% default, buy-side only)
    - Brokerage + NSE exchange txn + SEBI turnover fee
    - 18% GST on (brokerage + exchange txn + SEBI fee)
    - Slippage (bps)
    """
    if notional <= 0:
        return 0.0
    stt = notional * cfg.stt_rate
    stamp = notional * cfg.stamp_duty_buy_rate
    brokerage = notional * cfg.brokerage_rate
    exch = notional * cfg.exchange_txn_rate
    sebi = notional * cfg.sebi_fee_rate
    gst = (brokerage + exch + sebi) * cfg.gst_rate
    slippage = notional * (cfg.slippage_bps / 10_000.0)
    return stt + stamp + brokerage + exch + sebi + gst + slippage


def calculate_sell_cost_inr(notional: float, cfg: IndianCostConfigSchema) -> float:
    """
    Sell-side Indian equity delivery charges + slippage:
    - STT (0.1% default)
    - Brokerage + NSE exchange txn + SEBI turnover fee
    - 18% GST on (brokerage + exchange txn + SEBI fee)
    - Flat DP charge (Rs 15.34 default, sell-side only)
    - Slippage (bps)
    """
    if notional <= 0:
        return 0.0
    stt = notional * cfg.stt_rate
    brokerage = notional * cfg.brokerage_rate
    exch = notional * cfg.exchange_txn_rate
    sebi = notional * cfg.sebi_fee_rate
    gst = (brokerage + exch + sebi) * cfg.gst_rate
    dp = cfg.dp_charge_sell_inr
    slippage = notional * (cfg.slippage_bps / 10_000.0)
    return stt + brokerage + exch + sebi + gst + dp + slippage


def round_trip_cost_inr(
    buy_notional: float,
    sell_notional: float,
    cfg: IndianCostConfigSchema,
) -> float:
    """Return total INR transaction + slippage costs for a completed delivery trade."""
    return calculate_buy_cost_inr(buy_notional, cfg) + calculate_sell_cost_inr(sell_notional, cfg)
