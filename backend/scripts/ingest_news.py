"""CLI script to ingest NSE filings and Indian financial news headlines."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.adapters.base import RawResponseCache
from app.adapters.demo_replay import DemoReplayNewsAdapter
from app.adapters.financial_rss import IndianFinancialRssAdapter
from app.adapters.google_news_rss import GoogleNewsRssAdapter
from app.adapters.nse_rss import NSERssFilingsAdapter
from app.config import get_settings
from app.db import get_connection, init_db, upsert_raw_items

DEFAULT_HISTORICAL_WINDOWS = [
    ("2025-01-01", "2025-04-01"),
    ("2025-04-01", "2025-07-01"),
    ("2025-07-01", "2025-10-01"),
    ("2025-10-01", "2026-01-01"),
    ("2026-01-01", "2026-04-01"),
    ("2026-04-01", "2026-07-01"),
    ("2026-07-01", "2026-10-01"),
    ("2026-10-01", "2026-12-18"),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest NSE corporate filings and financial news headlines.")
    parser.add_argument("--backfill", action="store_true", help="Include bounded historical Google News windows (2025-2026)")
    parser.add_argument("--demo", action="store_true", help="Replay from demo snapshot instead of live feeds")
    parser.add_argument("--save-demo-snapshot", action="store_true", help="Export raw_items to data/demo_snapshot/raw_items.json")
    args = parser.parse_args()

    settings = get_settings()
    init_db(settings)
    conn = get_connection(settings.db_file)
    try:
        cache = RawResponseCache(settings.raw_cache_path, conn)
        if args.demo:
            adapters = [DemoReplayNewsAdapter(settings.demo_snapshot_path)]
        else:
            windows = DEFAULT_HISTORICAL_WINDOWS if args.backfill else None
            adapters = [
                NSERssFilingsAdapter(cache=cache),
                IndianFinancialRssAdapter(cache=cache),
                GoogleNewsRssAdapter(cache=cache, date_windows=windows, request_delay_sec=0.15),
            ]

        total_fetched = 0
        total_inserted = 0
        for adapter in adapters:
            fetched = adapter.fetch_items()
            ins, skip = upsert_raw_items(conn, fetched)
            total_fetched += len(fetched)
            total_inserted += ins
            print(f"[{adapter.adapter_name}] fetched={len(fetched)} inserted={ins} skipped_dup={skip}")

        rows = conn.execute(
            """
            SELECT ticker, source_adapter, COUNT(*) AS cnt, MIN(published_at_ist) AS min_dt, MAX(published_at_ist) AS max_dt
            FROM raw_items
            GROUP BY ticker, source_adapter
            ORDER BY cnt DESC
            """
        ).fetchall()
        total_db = conn.execute("SELECT COUNT(*) FROM raw_items").fetchone()[0]
        print(f"\nTotal raw_items in SQLite: {total_db} (this run: fetched={total_fetched}, inserted={total_inserted})")
        for r in rows[:25]:
            print(f"  {r['ticker']:<12} {r['source_adapter']:<20} count={r['cnt']:<4} [{r['min_dt'][:10]} .. {r['max_dt'][:10]}]")

        if args.save_demo_snapshot:
            settings.demo_snapshot_path.mkdir(parents=True, exist_ok=True)
            all_rows = conn.execute(
                """
                SELECT dedup_hash, source_adapter, source_name, ticker, title, summary, url,
                       published_at_utc, published_at_ist, timestamp_precision, raw_cache_key, ingested_at
                FROM raw_items
                ORDER BY published_at_ist ASC
                """
            ).fetchall()
            out_path = settings.demo_snapshot_path / "raw_items.json"
            out_path.write_text(json.dumps([dict(r) for r in all_rows], indent=2), encoding="utf-8")
            print(f"Saved demo snapshot -> {out_path} ({len(all_rows)} items)")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
