"""Unit tests for deterministic return, momentum, and volatility calculations."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.quant.signals import compute_daily_signals


def _make_price_series(ticker: str, closes: list[float], volumes: list[float] | None = None) -> pd.DataFrame:
    dates = pd.bdate_range("2025-01-01", periods=len(closes)).strftime("%Y-%m-%d").tolist()
    vols = volumes or [1000.0] * len(closes)
    return pd.DataFrame(
        {
            "ticker": ticker,
            "date": dates,
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "adj_close": closes,
            "volume": vols,
            "source": "synthetic",
            "fetched_at": "2026-01-01T00:00:00Z",
        }
    )


def test_simple_return_and_momentum_math() -> None:
    # 25 days with constant 1% daily compounding
    stock_px = [100.0 * (1.01 ** i) for i in range(25)]
    bench_px = [20000.0 * (1.005 ** i) for i in range(25)]
    df = pd.concat([_make_price_series("RELIANCE", stock_px), _make_price_series("NIFTY50", bench_px)], ignore_index=True)

    sig = compute_daily_signals(df)
    rel = sig[sig["ticker"] == "RELIANCE"].reset_index(drop=True)

    assert pd.isna(rel.loc[0, "ret_1d"])
    assert rel.loc[1, "ret_1d"] == pytest.approx(0.01, rel=1e-9)
    assert rel.loc[5, "mom_5d"] == pytest.approx((1.01 ** 5) - 1.0, rel=1e-9)
    assert rel.loc[20, "mom_20d"] == pytest.approx((1.01 ** 20) - 1.0, rel=1e-9)

    expected_rel_mom = ((1.01 ** 20) - 1.0) - ((1.005 ** 20) - 1.0)
    assert rel.loc[20, "rel_mom_20d"] == pytest.approx(expected_rel_mom, rel=1e-9)


def test_realized_volatility_annualization() -> None:
    # Alternating +2% and -2% returns
    px = [100.0]
    for i in range(25):
        px.append(px[-1] * (1.02 if i % 2 == 0 else 0.98))
    df = pd.concat([_make_price_series("TCS", px), _make_price_series("NIFTY50", [100.0] * len(px))], ignore_index=True)

    sig = compute_daily_signals(df)
    tcs = sig[sig["ticker"] == "TCS"].reset_index(drop=True)
    expected_std = np.std(tcs.loc[1:20, "ret_1d"], ddof=1) * np.sqrt(252.0)
    assert tcs.loc[20, "vol_20d"] == pytest.approx(expected_std, rel=1e-9)
