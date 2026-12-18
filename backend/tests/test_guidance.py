"""Unit tests for deterministic live signal guidance and zero-look-ahead prior cohorts."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.quant.guidance import (
    NEGATIVE_CAUTION,
    QUALIFIES_LONG,
    WATCH_VOLUME,
    build_live_signal_guidance,
)
from app.quant.signals import compute_daily_signals


def _synthetic_prices_and_signals() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    dates = pd.bdate_range("2025-01-01", periods=165).strftime("%Y-%m-%d").tolist()
    rng = np.random.default_rng(12)
    rm = rng.normal(0.0004, 0.007, len(dates))
    ri = 0.0002 + 1.0 * rm + rng.normal(0.0, 0.004, len(dates))
    bench_px = 24000.0 * np.cumprod(1.0 + rm)
    rel_px = 1300.0 * np.cumprod(1.0 + ri)

    rows = []
    for i, d in enumerate(dates):
        rows.append(
            {
                "ticker": "NIFTY50",
                "date": d,
                "open": float(bench_px[i]),
                "high": float(bench_px[i]),
                "low": float(bench_px[i]),
                "close": float(bench_px[i]),
                "adj_close": float(bench_px[i]),
                "volume": 1e7,
                "source": "test",
                "fetched_at": "2026-01-01T00:00:00Z",
            }
        )
        # Day 140: high volume (4x); Day 145: normal volume (0.9x); Day 150: negative event
        vol = 4e6 if i == 140 else (0.9e6 if i == 145 else 1e6)
        rows.append(
            {
                "ticker": "RELIANCE",
                "date": d,
                "open": float(rel_px[i]),
                "high": float(rel_px[i]),
                "low": float(rel_px[i]),
                "close": float(rel_px[i]),
                "adj_close": float(rel_px[i]),
                "volume": vol,
                "source": "test",
                "fetched_at": "2026-01-01T00:00:00Z",
            }
        )
    prices_df = pd.DataFrame(rows)
    signals_df = compute_daily_signals(prices_df, benchmark_ticker="NIFTY50")
    return prices_df, signals_df, dates


def test_guidance_statuses_and_prior_cohort_isolation() -> None:
    prices_df, signals_df, dates = _synthetic_prices_and_signals()
    events = [
        {
            "id": 1,
            "ticker": "RELIANCE",
            "company": "Reliance Industries Limited",
            "event_type": "earnings",
            "direction": "positive",
            "confidence": 0.90,
            "title": "Earlier earnings beat",
            "key_catalyst": "Q1 beat",
            "source_name": "NSE",
            "source_link": "",
            "published_at_ist": f"{dates[140]}T08:30:00+05:30",
            "event_trading_date": dates[140],
            "alignment_rule": "pre_open",
        },
        {
            "id": 2,
            "ticker": "RELIANCE",
            "company": "Reliance Industries Limited",
            "event_type": "earnings",
            "direction": "positive",
            "confidence": 0.88,
            "title": "Later earnings update with low volume",
            "key_catalyst": "Q2 update",
            "source_name": "Mint",
            "source_link": "",
            "published_at_ist": f"{dates[145]}T08:30:00+05:30",
            "event_trading_date": dates[145],
            "alignment_rule": "pre_open",
        },
        {
            "id": 3,
            "ticker": "RELIANCE",
            "company": "Reliance Industries Limited",
            "event_type": "regulation",
            "direction": "negative",
            "confidence": 0.85,
            "title": "Regulatory penalty notice",
            "key_catalyst": "Penalty issued",
            "source_name": "ET",
            "source_link": "",
            "published_at_ist": f"{dates[150]}T08:30:00+05:30",
            "event_trading_date": dates[150],
            "alignment_rule": "pre_open",
        },
    ]

    guidance = build_live_signal_guidance(events, prices_df=prices_df, signals_df=signals_df, limit=10)
    by_id = {g["event_id"]: g for g in guidance}

    # Event 1 has 4x volume -> QUALIFIES_LONG, and strictly 0 prior events (must NOT see Event 2)
    assert by_id[1]["signal_status"] == QUALIFIES_LONG
    assert by_id[1]["cohort_n"] == 0
    assert by_id[1]["cohort_status"] == "insufficient_sample"

    # Event 2 has ~0.9x volume -> WATCH_VOLUME, and sees Event 1 (cohort_n == 1 < 5 -> insufficient_sample)
    assert by_id[2]["signal_status"] == WATCH_VOLUME
    assert by_id[2]["cohort_n"] == 1
    assert by_id[2]["cohort_status"] == "insufficient_sample"

    # Event 3 -> NEGATIVE_CAUTION
    assert by_id[3]["signal_status"] == NEGATIVE_CAUTION
