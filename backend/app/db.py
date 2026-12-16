"""SQLite + Parquet persistence layer for MarketMind AI."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Iterable

import pandas as pd

from app.config import Settings, get_settings
from app.schemas.data import PriceBarSchema, RawNewsItemSchema
from app.watchlist import WATCHLIST

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS watchlist (
    ticker TEXT PRIMARY KEY,
    yahoo_symbol TEXT NOT NULL,
    company_name TEXT NOT NULL,
    sector TEXT NOT NULL,
    aliases_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_cache_log (
    cache_key TEXT PRIMARY KEY,
    adapter_name TEXT NOT NULL,
    query_params_json TEXT NOT NULL,
    file_path TEXT NOT NULL,
    http_status INTEGER,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_hash TEXT NOT NULL UNIQUE,
    dedup_cluster_id TEXT,
    is_canonical INTEGER NOT NULL DEFAULT 1,
    source_adapter TEXT NOT NULL,
    source_name TEXT NOT NULL,
    ticker TEXT,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    published_at_utc TEXT NOT NULL,
    published_at_ist TEXT NOT NULL,
    timestamp_precision TEXT NOT NULL DEFAULT 'exact',
    raw_cache_key TEXT NOT NULL,
    ingested_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_raw_items_ticker_pub ON raw_items(ticker, published_at_ist);
CREATE INDEX IF NOT EXISTS idx_raw_items_cluster ON raw_items(dedup_cluster_id);

CREATE TABLE IF NOT EXISTS extracted_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_item_id INTEGER NOT NULL UNIQUE REFERENCES raw_items(id) ON DELETE CASCADE,
    is_relevant_corporate_event INTEGER NOT NULL,
    company TEXT NOT NULL,
    ticker TEXT NOT NULL,
    event_type TEXT NOT NULL,
    direction TEXT NOT NULL,
    sentiment_label TEXT NOT NULL,
    sentiment_score REAL NOT NULL,
    confidence REAL NOT NULL,
    key_catalyst TEXT NOT NULL,
    source_link TEXT NOT NULL DEFAULT '',
    published_at_ist TEXT NOT NULL,
    event_trading_date TEXT,
    alignment_rule TEXT,
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    extracted_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_ticker_date ON extracted_events(ticker, event_trading_date);
CREATE INDEX IF NOT EXISTS idx_events_type_dir ON extracted_events(event_type, direction);

CREATE TABLE IF NOT EXISTS daily_signals (
    ticker TEXT NOT NULL,
    date TEXT NOT NULL,
    close REAL NOT NULL,
    adj_close REAL NOT NULL,
    volume REAL NOT NULL,
    ret_1d REAL,
    mom_5d REAL,
    mom_20d REAL,
    mom_60d REAL,
    rel_mom_20d REAL,
    vol_20d REAL,
    vol_60d REAL,
    abn_vol_ratio REAL,
    abn_vol_zscore REAL,
    computed_at TEXT NOT NULL,
    PRIMARY KEY (ticker, date)
);

CREATE TABLE IF NOT EXISTS event_study_runs (
    run_id TEXT PRIMARY KEY,
    params_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS backtest_runs (
    run_id TEXT PRIMARY KEY,
    params_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with row factory and foreign keys enabled."""
    path = db_path or get_settings().db_file
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(settings: Settings | None = None, db_path: Path | None = None) -> None:
    """Create schema tables and seed the 20-stock NSE watchlist."""
    cfg = settings or get_settings()
    conn = get_connection(db_path or cfg.db_file)
    try:
        conn.executescript(SCHEMA_SQL)
        for stock in WATCHLIST:
            conn.execute(
                """
                INSERT INTO watchlist (ticker, yahoo_symbol, company_name, sector, aliases_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    yahoo_symbol = excluded.yahoo_symbol,
                    company_name = excluded.company_name,
                    sector = excluded.sector,
                    aliases_json = excluded.aliases_json
                """,
                (stock.ticker, stock.yahoo_symbol, stock.company_name, stock.sector, json.dumps(list(stock.aliases))),
            )
        conn.commit()
    finally:
        conn.close()


def log_raw_cache(
    conn: sqlite3.Connection,
    cache_key: str,
    adapter_name: str,
    query_params: dict,
    file_path: Path,
    http_status: int | None,
    fetched_at: str,
) -> None:
    """Record a raw fetched artifact in raw_cache_log."""
    conn.execute(
        """
        INSERT INTO raw_cache_log (cache_key, adapter_name, query_params_json, file_path, http_status, fetched_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(cache_key) DO UPDATE SET
            file_path = excluded.file_path,
            http_status = excluded.http_status,
            fetched_at = excluded.fetched_at
        """,
        (cache_key, adapter_name, json.dumps(query_params, sort_keys=True), str(file_path), http_status, fetched_at),
    )


def upsert_raw_items(conn: sqlite3.Connection, items: Iterable[RawNewsItemSchema]) -> tuple[int, int]:
    """Insert raw news/filing items idempotently. Returns (inserted, skipped)."""
    inserted = 0
    skipped = 0
    for item in items:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO raw_items (
                dedup_hash, source_adapter, source_name, ticker, title, summary, url,
                published_at_utc, published_at_ist, timestamp_precision, raw_cache_key, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.dedup_hash,
                item.source_adapter,
                item.source_name,
                item.ticker,
                item.title,
                item.summary,
                item.url,
                item.published_at_utc,
                item.published_at_ist,
                item.timestamp_precision,
                item.raw_cache_key,
                item.ingested_at,
            ),
        )
        if cur.rowcount == 1:
            inserted += 1
        else:
            skipped += 1
    conn.commit()
    return inserted, skipped


PRICE_COLUMNS = [
    "ticker",
    "date",
    "open",
    "high",
    "low",
    "close",
    "adj_close",
    "volume",
    "source",
    "fetched_at",
]


def save_prices_parquet(bars: list[PriceBarSchema], parquet_path: Path | None = None) -> pd.DataFrame:
    """Merge new price bars with existing Parquet file, deduplicating on (ticker, date)."""
    path = parquet_path or get_settings().parquet_file
    path.parent.mkdir(parents=True, exist_ok=True)
    new_df = pd.DataFrame([b.model_dump() for b in bars], columns=PRICE_COLUMNS)
    if path.exists():
        existing_df = pd.read_parquet(path)
        combined = pd.concat([existing_df, new_df], ignore_index=True)
    else:
        combined = new_df
    if not combined.empty:
        combined = (
            combined.sort_values(["ticker", "date", "fetched_at"])
            .drop_duplicates(subset=["ticker", "date"], keep="last")
            .reset_index(drop=True)
        )
    combined.to_parquet(path, index=False)
    return combined


def load_prices_parquet(parquet_path: Path | None = None) -> pd.DataFrame:
    """Load prices DataFrame from Parquet, returning empty frame with expected schema if absent."""
    path = parquet_path or get_settings().parquet_file
    if not path.exists():
        return pd.DataFrame(columns=PRICE_COLUMNS)
    df = pd.read_parquet(path)
    return df.sort_values(["ticker", "date"]).reset_index(drop=True)
