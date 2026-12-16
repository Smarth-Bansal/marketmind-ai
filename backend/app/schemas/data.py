"""Pydantic schemas for watchlist, price bars, raw news/filings, and source metadata."""

from typing import Literal
from pydantic import BaseModel, Field


class WatchlistItemSchema(BaseModel):
    ticker: str
    yahoo_symbol: str
    company_name: str
    sector: str
    aliases: list[str]


class PriceBarSchema(BaseModel):
    ticker: str
    date: str  # YYYY-MM-DD
    open: float
    high: float
    low: float
    close: float
    adj_close: float
    volume: float
    source: str
    fetched_at: str


class RawNewsItemSchema(BaseModel):
    dedup_hash: str
    source_adapter: str
    source_name: str
    ticker: str | None = None
    title: str
    summary: str = ""
    url: str = ""
    published_at_utc: str
    published_at_ist: str
    timestamp_precision: Literal["exact", "coarse"] = "exact"
    raw_cache_key: str
    ingested_at: str


class DataSourceLimitInfo(BaseModel):
    adapter_name: str
    domain: Literal["prices", "filings", "news", "demo"]
    status: Literal["active", "fallback", "blocked", "demo"]
    permits_research_use: bool
    limits: list[str] = Field(default_factory=list)
