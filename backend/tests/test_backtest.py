"""Unit tests for long-only strategy position limits, drawdown, and chronological OOS split."""

from __future__ import annotations

import pandas as pd
import pytest

from app.quant.backtest import StrategyCandidateEvent, run_backtest
from app.quant.signals import compute_daily_signals
from app.schemas.quant import BacktestRequestSchema, IndianCostConfigSchema


def test_backtest_oos_split_and_duplicate_ticker_guard() -> None:
    dates = pd.bdate_range("2025-01-01", periods=80).strftime("%Y-%m-%d").tolist()
    rows = []
    for i, d in enumerate(dates):
        px = 100.0 + i * 0.5
        rows.append({"ticker": "NIFTY50", "date": d, "open": 20000.0, "high": 20000.0, "low": 20000.0, "close": 20000.0, "adj_close": 20000.0, "volume": 1e6, "source": "s", "fetched_at": "t"})
        rows.append({"ticker": "TCS", "date": d, "open": px, "high": px, "low": px, "close": px, "adj_close": px, "volume": 1000.0, "source": "s", "fetched_at": "t"})
    df = pd.DataFrame(rows)

    # Trigger volume spikes in both IS (day 25, day 26 overlapping) and OOS (day 60)
    for idx in (25, 26, 60):
        df.loc[(df["ticker"] == "TCS") & (df["date"] == dates[idx]), "volume"] = 5000.0

    sig = compute_daily_signals(df)
    events = [
        StrategyCandidateEvent(1, "TCS", "earnings", "positive", 0.9, f"{dates[25]}T08:00:00+05:30", dates[25]),
        StrategyCandidateEvent(2, "TCS", "regulation", "positive", 0.9, f"{dates[26]}T08:00:00+05:30", dates[26]),  # Overlapping same ticker -> ignored
        StrategyCandidateEvent(3, "TCS", "earnings", "positive", 0.9, f"{dates[60]}T08:00:00+05:30", dates[60]),
    ]
    req = BacktestRequestSchema(
        holding_days=5,
        oos_split_ratio=0.65,
        costs=IndianCostConfigSchema(
            stt_rate=0.0, stamp_duty_buy_rate=0.0, exchange_txn_rate=0.0,
            sebi_fee_rate=0.0, brokerage_rate=0.0, gst_rate=0.0, dp_charge_sell_inr=0.0, slippage_bps=0.0
        ),
    )
    bt = run_backtest(events, prices_df=df, signals_df=sig, params=req)

    # Event 2 must be skipped due to open position in TCS
    assert bt.full_period.n_trades == 2
    assert bt.in_sample.n_trades == 1
    assert bt.out_of_sample.n_trades == 1
    assert bt.split_date is not None
    assert bt.in_sample.end_date < bt.split_date
    assert bt.out_of_sample.start_date >= bt.split_date
    assert bt.full_period.total_return_net > 0.0


def test_backtest_stop_loss_trailing_profit_lock_and_no_chase() -> None:
    dates = pd.bdate_range("2025-01-01", periods=50).strftime("%Y-%m-%d").tolist()
    # Flat 100, day 25 spikes +4% (104 -> chased!), day 30 flat 100, then rallies to 110 on day 33, drops to 107 on day 34
    closes = [100.0] * len(dates)
    closes[25] = 104.0
    closes[31] = 101.0
    closes[32] = 105.0
    closes[33] = 110.0
    closes[34] = 107.0  # -2.73% drop from peak 110 (> 1.5% trailing drop, while still +7% gain!)
    for k in range(35, len(dates)):
        closes[k] = 90.0  # collapses later if not exited early

    rows = []
    for i, d in enumerate(dates):
        vol = 5000.0 if i in (25, 30) else 1000.0
        rows.append({"ticker": "NIFTY50", "date": d, "open": 20000.0, "high": 20000.0, "low": 20000.0, "close": 20000.0, "adj_close": 20000.0, "volume": 1e6, "source": "s", "fetched_at": "t"})
        rows.append({"ticker": "TCS", "date": d, "open": closes[i], "high": closes[i], "low": closes[i], "close": closes[i], "adj_close": closes[i], "volume": vol, "source": "s", "fetched_at": "t"})
    df = pd.DataFrame(rows)
    sig = compute_daily_signals(df)

    events = [
        # Event 1 on day 25 had D0 return +4% -> filtered by max_d0_return=0.015
        StrategyCandidateEvent(1, "TCS", "m_and_a", "positive", 0.9, f"{dates[25]}T08:00:00+05:30", dates[25]),
        # Event 2 on day 30 had D0 return 0% -> enters at Open[31]=101, peaks at 110 (+8.9%), exits via trailing stop at 107 on day 34 before day 35 crash to 90!
        StrategyCandidateEvent(2, "TCS", "m_and_a", "positive", 0.9, f"{dates[30]}T08:00:00+05:30", dates[30]),
    ]
    req = BacktestRequestSchema(
        holding_days=10,
        min_abn_vol_ratio=1.5,
        max_d0_return=0.015,
        stop_loss_pct=3.0,
        trailing_activation_pct=2.0,
        trailing_drop_pct=1.5,
        costs=IndianCostConfigSchema(
            stt_rate=0.0, stamp_duty_buy_rate=0.0, exchange_txn_rate=0.0,
            sebi_fee_rate=0.0, brokerage_rate=0.0, gst_rate=0.0, dp_charge_sell_inr=0.0, slippage_bps=0.0
        ),
    )
    bt = run_backtest(events, prices_df=df, signals_df=sig, params=req)
    assert bt.full_period.n_trades == 1
    tr = bt.trades[0]
    assert tr.event_id == 2
    assert tr.exit_date == dates[34]
    assert tr.exit_price == 107.0
    assert tr.net_return > 0.05
