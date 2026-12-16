"""Abstract base classes, raw response caching, and timestamp utilities for data adapters."""

from __future__ import annotations

import hashlib
import json
import re
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from sqlite3 import Connection
from zoneinfo import ZoneInfo

from app.db import log_raw_cache
from app.schemas.data import DataSourceLimitInfo, PriceBarSchema, RawNewsItemSchema

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_utc_and_ist(dt: datetime) -> tuple[str, str]:
    """Convert an aware datetime to canonical UTC and IST ISO-8601 strings."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt_utc = dt.astimezone(UTC)
    dt_ist = dt.astimezone(IST)
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), dt_ist.strftime("%Y-%m-%dT%H:%M:%S+05:30")


def parse_rfc2822_timestamp(raw_ts: str) -> tuple[str, str, str]:
    """Parse RFC 2822 pubDate and infer precision ('exact' vs 'coarse')."""
    dt = parsedate_to_datetime(raw_ts.strip())
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt_utc = dt.astimezone(UTC)
    # Google News often normalizes historical archive timestamps to 07:00:00 or 08:00:00 GMT
    age_days = (datetime.now(UTC) - dt_utc).days
    is_round_hour = dt_utc.minute == 0 and dt_utc.second == 0 and dt_utc.hour in (0, 7, 8)
    precision = "coarse" if (age_days > 7 and is_round_hour) else "exact"
    utc_str, ist_str = to_utc_and_ist(dt_utc)
    return utc_str, ist_str, precision


def strip_html(text: str) -> str:
    """Remove HTML tags and collapse whitespace cleanly."""
    clean = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", clean).strip()


def make_dedup_hash(ticker: str | None, title: str, url: str) -> str:
    """Create deterministic SHA-256 hash for exact deduplication."""
    norm_title = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    norm_url = (url or "").split("?")[0].strip().lower()
    payload = f"{ticker or 'UNK'}|{norm_title}|{norm_url}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class RawResponseCache:
    """Persists raw HTTP responses to disk and logs them in SQLite."""

    def __init__(self, cache_dir: Path, conn: Connection | None = None) -> None:
        self.cache_dir = cache_dir
        self.conn = conn

    def make_key(self, adapter_name: str, query_params: dict) -> str:
        raw = json.dumps({"adapter": adapter_name, "params": query_params}, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def save(
        self,
        adapter_name: str,
        query_params: dict,
        content: bytes | str,
        ext: str = "json",
        http_status: int | None = 200,
    ) -> tuple[str, Path]:
        key = self.make_key(adapter_name, query_params)
        target_dir = self.cache_dir / adapter_name
        target_dir.mkdir(parents=True, exist_ok=True)
        file_path = target_dir / f"{key}.{ext}"
        if isinstance(content, bytes):
            file_path.write_bytes(content)
        else:
            file_path.write_text(content, encoding="utf-8")
        if self.conn is not None:
            log_raw_cache(
                self.conn,
                cache_key=key,
                adapter_name=adapter_name,
                query_params=query_params,
                file_path=file_path,
                http_status=http_status,
                fetched_at=utc_now_iso(),
            )
            self.conn.commit()
        return key, file_path


class MarketDataAdapter(ABC):
    """Swappable adapter interface for daily OHLCV and benchmark data."""

    @abstractmethod
    def fetch_daily_prices(
        self,
        symbols: dict[str, str],  # canonical ticker -> provider symbol
        start_date: str,
        end_date: str,
    ) -> list[PriceBarSchema]:
        """Fetch daily price bars for the given ticker->symbol mapping."""

    @abstractmethod
    def source_info(self) -> DataSourceLimitInfo:
        """Describe source status, permissions, and known limits."""


class NewsFilingsAdapter(ABC):
    """Swappable adapter interface for corporate filings and financial news."""

    @abstractmethod
    def fetch_items(self) -> list[RawNewsItemSchema]:
        """Fetch normalized news/filing items matched to watchlist tickers."""

    @abstractmethod
    def source_info(self) -> DataSourceLimitInfo:
        """Describe source status, permissions, and known limits."""
