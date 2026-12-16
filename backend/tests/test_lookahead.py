"""Unit tests verifying strict look-ahead bias prevention across signals, event study, and backtest."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.quant.backtest import StrategyCandidateEvent, run_backtest
from app.quant.event_study import EventStudyInputEvent, run_event_study
from app.quant.signals import compute_daily_signals
from app.schemas.quant import BacktestRequestSchema, IndianCostConfigSchema


def _build_synthetic_panel(n_days: int = 160) -> pd.DataFrame:
    dates = pd.bdate_range("2025-01-01", periods=n_days).strftime("%Y-%m-%d").tolist()
    rng = np.random.default_rng(42)
    rm = rng.normal(0.0005, 0.008, size=n_days)
    ri = 0.0002 + 1.1 * rm + rng.normal(0.0, 0.004, size=n_days)

    bench_close = 20000.0 * np.cumprod(1.0 + rm)
    stock_close = 1000.0 * np.cumprod(1.0 + ri)

    rows = []
    for i, d in enumerate(dates):
        rows.append(
            {
                "ticker": "NIFTY50",
                "date": d,
                "open": bench_close[i],
                "high": bench_close[i],
                "low": bench_close[i],
                "close": bench_close[i],
                "adj_close": bench_close[i],
                "volume": 1_000_000.0,
                "source": "synth",
                "fetched_at": "2026-01-01T00:00:00Z",
            }
        )
        rows.append(
            {
                "ticker": "RELIANCE",
                "date": d,
                "open": stock_close[i] * 0.99,
                "high": stock_close[i] * 1.01,
                "low": stock_close[i] * 0.98,
                "close": stock_close[i],
                "adj_close": stock_close[i],
                "volume": 100_000.0,
                "source": "synth",
                "fetched_at": "2026-01-01T00:00:00Z",
            }
        )
    return pd.DataFrame(rows)


def test_abnormal_volume_baseline_excludes_current_day_t() -> None:
    df = _build_synthetic_panel(40)
    # Massive 10x spike on day 25 must NOT pollute day 25's own trailing baseline
    mask = (df["ticker"] == "RELIANCE") & (df["date"] == df[df["ticker"] == "RELIANCE"]["date"].iloc[25])
    df.loc[mask, "volume"] = 1_000_000.0

    sig = compute_daily_signals(df)
    rel = sig[sig["ticker"] == "RELIANCE"].reset_index(drop=True)
    # Trailing baseline mean of prior 20 days is strictly 100,000 -> ratio must be exactly 10.0
    assert rel.loc[25, "abn_vol_ratio"] == pytest.approx(10.0, rel=1e-9)


def test_estimation_window_strictly_ends_before_event_window() -> None:
    df = _build_synthetic_panel(160)
    dates = sorted(df[df["ticker"] == "NIFTY50"]["date"].unique())
    d0 = dates[135]

    # Inject a huge +20% jump on tau = -3 (inside event window, AFTER estimation window [-120, -11])
    tau_minus_3 = dates[132]
    df.loc[(df["ticker"] == "RELIANCE") & (df["date"] >= tau_minus_3), ["close", "adj_close"]] *= 1.20

    ev = EventStudyInputEvent(
        event_id=1,
        ticker="RELIANCE",
        company="Reliance",
        event_type="earnings",
        direction="positive",
        published_at_ist=f"{d0}T08:00:00+05:30",
        event_trading_date=d0,
    )
    res_with_jump = run_event_study([ev], prices_df=df, target_event=ev, min_sample_size=5)

    # Estimation alpha/beta must be untouched by the jump at tau=-3!
    df_clean = _build_synthetic_panel(160)
    res_clean = run_event_study([ev], prices_df=df_clean, target_event=ev, min_sample_size=5)
    assert res_with_jump.single_event_alpha == pytest.approx(res_clean.single_event_alpha, rel=1e-9)
    assert res_with_jump.single_event_beta == pytest.approx(res_clean.single_event_beta, rel=1e-9)


def test_similar_past_events_never_include_future_events() -> None:
    df = _build_synthetic_panel(160)
    dates = sorted(df[df["ticker"] == "NIFTY50"]["date"].unique())
    past_ev = EventStudyInputEvent(1, "RELIANCE", "Reliance", "earnings", "positive", f"{dates[125]}T10:00:00+05:30", dates[125], "Past")
    target_ev = EventStudyInputEvent(2, "RELIANCE", "Reliance", "earnings", "positive", f"{dates[135]}T10:00:00+05:30", dates[135], "Target")
    future_ev = EventStudyInputEvent(3, "RELIANCE", "Reliance", "earnings", "positive", f"{dates[145]}T10:00:00+05:30", dates[145], "Future")

    res = run_event_study([past_ev, target_ev, future_ev], prices_df=df, target_event=target_ev)
    sim_ids = [s.event_id for s in res.similar_past_events]
    assert sim_ids == [1]


def test_backtest_enters_at_next_session_open_after_d0_volume_confirmation() -> None:
    df = _build_synthetic_panel(60)
    dates = sorted(df[df["ticker"] == "NIFTY50"]["date"].unique())
    d0 = dates[30]
    d1 = dates[31]

    # Abnormal volume spike on d0
    df.loc[(df["ticker"] == "RELIANCE") & (df["date"] == d0), "volume"] = 500_000.0
    sig = compute_daily_signals(df)

    ev = StrategyCandidateEvent(1, "RELIANCE", "earnings", "positive", 0.9, f"{d0}T10:00:00+05:30", d0)
    req = BacktestRequestSchema(
        holding_days=3,
        costs=IndianCostConfigSchema(
            stt_rate=0.0, stamp_duty_buy_rate=0.0, exchange_txn_rate=0.0,
            sebi_fee_rate=0.0, brokerage_rate=0.0, gst_rate=0.0, dp_charge_sell_inr=0.0, slippage_bps=0.0
        ),
    )
    bt = run_backtest([ev], prices_df=df, signals_df=sig, params=req)
    assert len(bt.trades) == 1
    assert bt.trades[0].event_trading_date == d0
    assert bt.trades[0].entry_date == d1  # Strictly Open[D0 + 1]
    expected_open = float(df[(df["ticker"] == "RELIANCE") & (df["date"] == d1)]["open"].iloc[0])
    assert bt.trades[0].entry_price == pytest.approx(expected_open, rel=1e-9)
