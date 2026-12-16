"""Deterministic daily signals: momentum, volatility, and look-ahead-free abnormal volume."""

from __future__ import annotations

import numpy as np
import pandas as pd


def compute_daily_signals(
    prices_df: pd.DataFrame,
    benchmark_ticker: str = "NIFTY50",
) -> pd.DataFrame:
    """
    Compute causal daily signals per ticker from daily OHLCV prices.

    Look-ahead protection:
    - Abnormal volume ratio & z-score at day t compare Volume[t] ONLY against
      trailing days [t-20, t-1] (via .shift(1)), never including t in the baseline.
    """
    if prices_df.empty:
        return pd.DataFrame()

    df = prices_df.copy()
    df["date"] = df["date"].astype(str)
    df = df.sort_values(["ticker", "date"]).reset_index(drop=True)

    # Benchmark 20d momentum lookup by date
    bench = df[df["ticker"] == benchmark_ticker].copy()
    bench["bench_mom_20d"] = bench["adj_close"] / bench["adj_close"].shift(20) - 1.0
    bench_map = bench.set_index("date")["bench_mom_20d"]

    frames: list[pd.DataFrame] = []
    for ticker, grp in df.groupby("ticker", sort=False):
        g = grp.sort_values("date").copy()
        adj = g["adj_close"].astype(float)
        vol = g["volume"].astype(float)

        g["ret_1d"] = adj.pct_change(1)
        g["mom_5d"] = adj / adj.shift(5) - 1.0
        g["mom_20d"] = adj / adj.shift(20) - 1.0
        g["mom_60d"] = adj / adj.shift(60) - 1.0
        g["rel_mom_20d"] = g["mom_20d"] - g["date"].map(bench_map)

        g["vol_20d"] = g["ret_1d"].rolling(20, min_periods=20).std(ddof=1) * np.sqrt(252.0)
        g["vol_60d"] = g["ret_1d"].rolling(60, min_periods=60).std(ddof=1) * np.sqrt(252.0)

        # Strictly trailing 20-day baseline [t-20, t-1] excluding day t
        prev_vol = vol.shift(1)
        vol_mean = prev_vol.rolling(20, min_periods=15).mean()
        vol_std = prev_vol.rolling(20, min_periods=15).std(ddof=1)

        g["abn_vol_ratio"] = np.where(vol_mean > 0, vol / vol_mean, np.nan)
        g["abn_vol_zscore"] = np.where(vol_std > 0, (vol - vol_mean) / vol_std, np.nan)
        frames.append(g)

    result = pd.concat(frames, ignore_index=True)
    return result
