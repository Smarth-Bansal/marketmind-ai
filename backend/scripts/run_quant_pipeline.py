"""CLI script to compute daily signals, align extracted events, and print quant diagnostics."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.adapters.base import utc_now_iso
from app.config import get_settings
from app.db import get_connection, init_db, load_prices_parquet
from app.quant.backtest import StrategyCandidateEvent, run_backtest
from app.quant.calendar import NSETradingCalendar, align_event_to_trading_day
from app.quant.event_study import EventStudyInputEvent, run_event_study
from app.quant.signals import compute_daily_signals


def sync_signals_and_alignments() -> dict:
    """Persist computed daily_signals and update extracted_events alignment columns."""
    settings = get_settings()
    init_db(settings)
    prices_df = load_prices_parquet(settings.parquet_file)
    if prices_df.empty:
        raise RuntimeError("No prices found in prices.parquet. Run scripts/ingest_prices.py first.")

    signals_df = compute_daily_signals(prices_df)
    now_iso = utc_now_iso()
    calendar = NSETradingCalendar.from_prices_df(prices_df)

    conn = get_connection(settings.db_file)
    try:
        conn.execute("DELETE FROM daily_signals")
        rows_to_insert = []
        for _, r in signals_df.iterrows():
            rows_to_insert.append(
                (
                    str(r["ticker"]),
                    str(r["date"]),
                    float(r["close"]),
                    float(r["adj_close"]),
                    float(r["volume"]),
                    None if pd.isna(r["ret_1d"]) else float(r["ret_1d"]),
                    None if pd.isna(r["mom_5d"]) else float(r["mom_5d"]),
                    None if pd.isna(r["mom_20d"]) else float(r["mom_20d"]),
                    None if pd.isna(r["mom_60d"]) else float(r["mom_60d"]),
                    None if pd.isna(r["rel_mom_20d"]) else float(r["rel_mom_20d"]),
                    None if pd.isna(r["vol_20d"]) else float(r["vol_20d"]),
                    None if pd.isna(r["vol_60d"]) else float(r["vol_60d"]),
                    None if pd.isna(r["abn_vol_ratio"]) else float(r["abn_vol_ratio"]),
                    None if pd.isna(r["abn_vol_zscore"]) else float(r["abn_vol_zscore"]),
                    now_iso,
                )
            )
        conn.executemany(
            """
            INSERT INTO daily_signals (
                ticker, date, close, adj_close, volume, ret_1d, mom_5d, mom_20d, mom_60d,
                rel_mom_20d, vol_20d, vol_60d, abn_vol_ratio, abn_vol_zscore, computed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )

        # Align extracted events with raw_items precision
        ev_rows = conn.execute(
            """
            SELECT e.id, e.published_at_ist, r.timestamp_precision
            FROM extracted_events e
            JOIN raw_items r ON r.id = e.raw_item_id
            """
        ).fetchall()
        aligned_count = 0
        for ev in ev_rows:
            d0, rule = align_event_to_trading_day(
                ev["published_at_ist"],
                calendar=calendar,
                timestamp_precision=ev["timestamp_precision"],
                market_cutoff_ist=settings.market_cutoff_ist,
            )
            conn.execute(
                "UPDATE extracted_events SET event_trading_date = ?, alignment_rule = ? WHERE id = ?",
                (d0, rule, ev["id"]),
            )
            aligned_count += 1

        conn.commit()

        latest_date = str(signals_df[signals_df["ticker"] != "NIFTY50"]["date"].max())
        latest_top = signals_df[
            (signals_df["date"] == latest_date) & (signals_df["ticker"] != "NIFTY50")
        ].sort_values("abn_vol_ratio", ascending=False)

        summary = {
            "signals_rows": len(rows_to_insert),
            "latest_trading_date": latest_date,
            "aligned_events": aligned_count,
            "top_abn_vol_latest": [
                {
                    "ticker": r["ticker"],
                    "close": round(float(r["close"]), 2),
                    "mom_20d_pct": None if pd.isna(r["mom_20d"]) else round(float(r["mom_20d"]) * 100, 2),
                    "vol_20d_pct": None if pd.isna(r["vol_20d"]) else round(float(r["vol_20d"]) * 100, 2),
                    "abn_vol_ratio": None if pd.isna(r["abn_vol_ratio"]) else round(float(r["abn_vol_ratio"]), 2),
                }
                for _, r in latest_top.head(5).iterrows()
            ],
        }

        # Run event study & backtest if relevant extracted events exist
        rel_rows = conn.execute(
            """
            SELECT id, ticker, company, event_type, direction, confidence, key_catalyst,
                   published_at_ist, event_trading_date
            FROM extracted_events
            WHERE is_relevant_corporate_event = 1 AND event_trading_date IS NOT NULL
            ORDER BY published_at_ist ASC
            """
        ).fetchall()
        if rel_rows:
            es_events = [
                EventStudyInputEvent(
                    event_id=r["id"],
                    ticker=r["ticker"],
                    company=r["company"],
                    event_type=r["event_type"],
                    direction=r["direction"],
                    published_at_ist=r["published_at_ist"],
                    event_trading_date=r["event_trading_date"],
                    key_catalyst=r["key_catalyst"],
                    confidence=r["confidence"],
                )
                for r in rel_rows
            ]
            es = run_event_study(es_events, prices_df=prices_df, signals_df=signals_df)
            bt_events = [
                StrategyCandidateEvent(
                    event_id=r["id"],
                    ticker=r["ticker"],
                    event_type=r["event_type"],
                    direction=r["direction"],
                    confidence=r["confidence"],
                    published_at_ist=r["published_at_ist"],
                    event_trading_date=r["event_trading_date"],
                )
                for r in rel_rows
            ]
            bt = run_backtest(bt_events, prices_df=prices_df, signals_df=signals_df)
            summary["event_study_n_valid"] = es.n_valid
            summary["backtest_n_trades"] = bt.full_period.n_trades
            summary["backtest_net_return"] = bt.full_period.total_return_net

        return summary
    finally:
        conn.close()


if __name__ == "__main__":
    print(json.dumps(sync_signals_and_alignments(), indent=2))
