"""SQLite + Parquet persistence layer for MarketMind AI."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import shutil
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
CREATE INDEX IF NOT EXISTS idx_raw_items_canonical_ticker ON raw_items(is_canonical, ticker);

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
CREATE INDEX IF NOT EXISTS idx_events_relevant_pub ON extracted_events(is_relevant_corporate_event, published_at_ist DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_events_relevant_ticker_pub ON extracted_events(is_relevant_corporate_event, ticker, published_at_ist DESC, id DESC);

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

CREATE TABLE IF NOT EXISTS trader_risk_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    capital_inr REAL NOT NULL DEFAULT 100000.0,
    max_loss_pct REAL NOT NULL DEFAULT 3.0,
    trailing_activation_pct REAL NOT NULL DEFAULT 2.0,
    trailing_drop_pct REAL NOT NULL DEFAULT 1.5,
    max_position_pct REAL NOT NULL DEFAULT 20.0,
    max_holding_days INTEGER NOT NULL DEFAULT 10,
    exit_on_negative_news INTEGER NOT NULL DEFAULT 1,
    news_lookback_days INTEGER NOT NULL DEFAULT 3,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trader_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL,
    company TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    quantity REAL NOT NULL,
    entry_price REAL NOT NULL,
    entry_time_ist TEXT NOT NULL,
    peak_price REAL NOT NULL,
    peak_time_ist TEXT NOT NULL,
    max_loss_pct REAL NOT NULL,
    trailing_activation_pct REAL NOT NULL,
    trailing_drop_pct REAL NOT NULL,
    max_holding_days INTEGER NOT NULL DEFAULT 10,
    exit_on_negative_news INTEGER NOT NULL DEFAULT 1,
    event_id INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    exit_price REAL,
    exit_time_ist TEXT,
    exit_reason TEXT,
    realized_net_pnl_inr REAL,
    realized_net_return REAL
);

CREATE INDEX IF NOT EXISTS idx_trader_positions_status ON trader_positions(status, ticker);
"""


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with row factory, WAL mode, busy timeout, and foreign keys enabled."""
    path = db_path or get_settings().db_file
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(settings: Settings | None = None, db_path: Path | None = None) -> None:
    """Create schema tables and seed the 20-stock NSE watchlist."""
    cfg = settings or get_settings()
    conn = get_connection(db_path or cfg.db_file)
    try:
        conn.executescript(SCHEMA_SQL)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(trader_risk_config)").fetchall()}
        if "news_lookback_days" not in cols:
            conn.execute("ALTER TABLE trader_risk_config ADD COLUMN news_lookback_days INTEGER NOT NULL DEFAULT 3")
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
        now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        conn.execute(
            "INSERT OR IGNORE INTO trader_risk_config (id, updated_at) VALUES (1, ?)",
            (now_utc,),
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


def seed_cache_from_demo_snapshot(settings: Settings | None = None) -> dict[str, int]:
    """Seed empty runtime cache (e.g. fresh Cloud Run container) from bundled demo_snapshot."""
    cfg = settings or get_settings()
    seeded_prices = 0
    seeded_events = 0

    demo_pq = cfg.demo_snapshot_path / "prices.parquet"
    if not cfg.parquet_file.exists() and demo_pq.exists():
        cfg.parquet_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(demo_pq, cfg.parquet_file)
        seeded_prices = 1

    init_db(cfg)
    demo_ev = cfg.demo_snapshot_path / "extracted_events.json"
    if not demo_ev.exists():
        return {"seeded_prices": seeded_prices, "seeded_events": 0}

    conn = get_connection(cfg.db_file)
    try:
        existing_cnt = int(conn.execute("SELECT COUNT(*) FROM extracted_events").fetchone()[0])
        if existing_cnt > 0:
            return {"seeded_prices": seeded_prices, "seeded_events": 0}

        rows = json.loads(demo_ev.read_text(encoding="utf-8"))
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        for r in rows:
            ticker = str(r.get("ticker") or "")
            title = str(r.get("title") or r.get("key_catalyst") or "")
            url = str(r.get("source_link") or r.get("url") or "")
            pub_ist = str(r.get("published_at_ist") or now_iso)
            seed = f"{ticker}|{title.lower().strip()}|{url}|{pub_ist}"
            dedup_hash = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]

            conn.execute(
                """
                INSERT OR IGNORE INTO raw_items (
                    dedup_hash, is_canonical, source_adapter, source_name, ticker,
                    title, summary, url, published_at_utc, published_at_ist,
                    timestamp_precision, raw_cache_key, ingested_at
                ) VALUES (?, 1, ?, ?, ?, ?, '', ?, ?, ?, ?, 'demo_seed', ?)
                """,
                (
                    dedup_hash,
                    str(r.get("source_adapter") or "demo_replay"),
                    str(r.get("source_name") or "Demo Snapshot"),
                    ticker or None,
                    title,
                    url,
                    pub_ist,
                    pub_ist,
                    str(r.get("timestamp_precision") or "exact"),
                    now_iso,
                ),
            )
            raw_row = conn.execute("SELECT id FROM raw_items WHERE dedup_hash = ?", (dedup_hash,)).fetchone()
            if raw_row is None:
                continue
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO extracted_events (
                    raw_item_id, is_relevant_corporate_event, company, ticker,
                    event_type, direction, sentiment_label, sentiment_score,
                    confidence, key_catalyst, source_link, published_at_ist,
                    event_trading_date, alignment_rule, model_name, prompt_version, extracted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    raw_row["id"],
                    1 if r.get("is_relevant_corporate_event", 1) else 0,
                    str(r.get("company") or ticker),
                    ticker,
                    str(r.get("event_type") or "non_material"),
                    str(r.get("direction") or "neutral"),
                    str(r.get("sentiment_label") or "neutral"),
                    float(r.get("sentiment_score", 0.0)),
                    float(r.get("confidence", 0.0)),
                    str(r.get("key_catalyst") or title[:200]),
                    url,
                    pub_ist,
                    r.get("event_trading_date"),
                    r.get("alignment_rule"),
                    str(r.get("model_name") or cfg.gemini_model),
                    str(r.get("prompt_version") or cfg.prompt_version),
                    str(r.get("extracted_at") or now_iso),
                ),
            )
            if cur.rowcount == 1:
                seeded_events += 1
        conn.commit()
        return {"seeded_prices": seeded_prices, "seeded_events": seeded_events}
    finally:
        conn.close()
