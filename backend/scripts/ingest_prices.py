"""CLI script to ingest daily OHLCV prices for the 20 NSE watchlist stocks + Nifty 50."""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.adapters.base import RawResponseCache
from app.adapters.demo_replay import DemoReplayMarketAdapter
from app.adapters.yahoo_prices import YFinanceAdapter
from app.config import get_settings
from app.db import get_connection, init_db, save_prices_parquet
from app.watchlist import BENCHMARK_TICKER, BENCHMARK_YAHOO_SYMBOL, WATCHLIST


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest NSE watchlist + Nifty 50 daily prices.")
    parser.add_argument("--start", default="2024-06-01", help="Start date YYYY-MM-DD")
    parser.add_argument(
        "--end",
        default=(datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d"),
        help="End date YYYY-MM-DD (exclusive in yfinance)",
    )
    parser.add_argument("--demo", action="store_true", help="Replay from demo snapshot instead of live fetch")
    parser.add_argument("--save-demo-snapshot", action="store_true", help="Copy resulting Parquet into data/demo_snapshot/")
    args = parser.parse_args()

    settings = get_settings()
    init_db(settings)

    symbols = {s.ticker: s.yahoo_symbol for s in WATCHLIST}
    symbols[BENCHMARK_TICKER] = BENCHMARK_YAHOO_SYMBOL

    conn = get_connection(settings.db_file)
    try:
        cache = RawResponseCache(settings.raw_cache_path, conn)
        adapter = DemoReplayMarketAdapter(settings.demo_snapshot_path) if args.demo else YFinanceAdapter(cache=cache)
        bars = adapter.fetch_daily_prices(symbols, start_date=args.start, end_date=args.end)
    finally:
        conn.close()

    if not bars:
        print("WARNING: No price bars fetched.", file=sys.stderr)
        sys.exit(1)

    df = save_prices_parquet(bars, settings.parquet_file)
    if args.save_demo_snapshot:
        settings.demo_snapshot_path.mkdir(parents=True, exist_ok=True)
        shutil.copy2(settings.parquet_file, settings.demo_snapshot_path / "prices.parquet")

    counts = df.groupby("ticker")["date"].agg(["count", "min", "max"])
    print(f"Saved {len(df)} total bars across {df['ticker'].nunique()} symbols -> {settings.parquet_file}")
    print(counts.to_string())


if __name__ == "__main__":
    main()
