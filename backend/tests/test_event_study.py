"""Unit tests for market-model OLS recovery, CAR horizons, and small-sample significance guards."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.quant.event_study import EventStudyInputEvent, run_event_study


def _exact_linear_panel(n_days: int = 160, alpha: float = 0.001, beta: float = 1.5) -> pd.DataFrame:
    dates = pd.bdate_range("2025-01-01", periods=n_days).strftime("%Y-%m-%d").tolist()
    rm = np.array([0.005 if i % 2 == 0 else -0.003 for i in range(n_days)])
    ri = alpha + beta * rm
    bench_px = 10000.0 * np.cumprod(1.0 + rm)
    stock_px = 500.0 * np.cumprod(1.0 + ri)

    rows = []
    for i, d in enumerate(dates):
        rows.append({"ticker": "NIFTY50", "date": d, "open": bench_px[i], "high": bench_px[i], "low": bench_px[i], "close": bench_px[i], "adj_close": bench_px[i], "volume": 1e6, "source": "s", "fetched_at": "t"})
        rows.append({"ticker": "INFY", "date": d, "open": stock_px[i], "high": stock_px[i], "low": stock_px[i], "close": stock_px[i], "adj_close": stock_px[i], "volume": 1e5, "source": "s", "fetched_at": "t"})
    return pd.DataFrame(rows)


def test_ols_alpha_beta_and_car_recovery() -> None:
    df = _exact_linear_panel(160, alpha=0.001, beta=1.5)
    dates = sorted(df[df["ticker"] == "NIFTY50"]["date"].unique())
    d0 = dates[135]

    # Inject exact +5% abnormal return on d0 (applied permanently to subsequent prices)
    df.loc[(df["ticker"] == "INFY") & (df["date"] >= d0), ["close", "adj_close"]] *= 1.05

    ev = EventStudyInputEvent(1, "INFY", "Infosys", "earnings", "positive", f"{d0}T08:00:00+05:30", d0)
    res = run_event_study([ev], prices_df=df, target_event=ev, min_sample_size=5)

    assert res.n_valid == 1
    assert res.single_event_alpha == pytest.approx(0.001, abs=1e-7)
    assert res.single_event_beta == pytest.approx(1.5, abs=1e-6)
    # On d0, return jumps by ~5% over expected
    assert res.single_event_horizons["[0, 0]"] == pytest.approx(0.05, abs=2e-3)
    # Small sample guard (n=1 < 5) must suppress p-values
    h0 = next(h for h in res.horizons if h.horizon == "[0, 0]")
    assert h0.status == "insufficient_sample"
    assert h0.t_stat is None
    assert h0.p_value is None


def test_significance_test_runs_when_n_at_least_5() -> None:
    df = _exact_linear_panel(200, alpha=0.0, beta=1.0)
    dates = sorted(df[df["ticker"] == "NIFTY50"]["date"].unique())
    event_indices = [125, 138, 151, 164, 177]
    events = []
    for k, idx in enumerate(event_indices):
        d0 = dates[idx]
        # Give each event a consistent +3% positive shock on d0
        df.loc[(df["ticker"] == "INFY") & (df["date"] >= d0), ["close", "adj_close"]] *= 1.03
        events.append(EventStudyInputEvent(k + 1, "INFY", "Infosys", "earnings", "positive", f"{d0}T08:00:00+05:30", d0))

    res = run_event_study(events, prices_df=df, min_sample_size=5)
    h0 = next(h for h in res.horizons if h.horizon == "[0, 0]")
    assert h0.status == "ok"
    assert h0.n_events == 5
    assert h0.p_value is not None and h0.p_value < 0.05
    assert h0.is_significant_5pct is True
