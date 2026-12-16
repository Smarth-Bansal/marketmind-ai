"""API response and request Pydantic schemas."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

from app.schemas.data import DataSourceLimitInfo
from app.schemas.events import GroundedExplanationLLM
from app.schemas.quant import BacktestResultSchema, EventStudyResultSchema


class RuntimeStatusResponse(BaseModel):
    status: Literal["ok"]
    mode: Literal["live", "demo"]
    is_demo: bool
    demo_banner: str | None = None
    gemini_configured: bool
    gemini_model: str
    counts: dict[str, int]
    latest_price_date: str | None = None
    data_sources: list[DataSourceLimitInfo] = Field(default_factory=list)
    disclosures: list[str] = Field(default_factory=list)


class WatchlistRowResponse(BaseModel):
    ticker: str
    company_name: str
    sector: str
    latest_date: str | None = None
    close: float | None = None
    ret_1d: float | None = None
    mom_5d: float | None = None
    mom_20d: float | None = None
    mom_60d: float | None = None
    rel_mom_20d: float | None = None
    vol_20d: float | None = None
    abn_vol_ratio: float | None = None
    abn_vol_zscore: float | None = None
    recent_event_count: int = 0


class WatchlistResponse(BaseModel):
    mode: Literal["live", "demo"]
    benchmark: dict[str, Any]
    stocks: list[WatchlistRowResponse]


class EventFeedItemResponse(BaseModel):
    id: int
    raw_item_id: int
    ticker: str
    company: str
    event_type: str
    direction: str
    sentiment_label: str
    sentiment_score: float
    confidence: float
    key_catalyst: str
    title: str
    source_name: str
    source_adapter: str
    source_link: str
    published_at_ist: str
    timestamp_precision: str
    event_trading_date: str | None = None
    alignment_rule: str | None = None
    ret_1d_d0: float | None = None
    abn_vol_ratio_d0: float | None = None


class EventsListResponse(BaseModel):
    mode: Literal["live", "demo"]
    total: int
    events: list[EventFeedItemResponse]


class ExplanationResponse(BaseModel):
    event_id: int
    mode: Literal["live", "demo"]
    model_name: str
    explanation: GroundedExplanationLLM
    computed_evidence: dict[str, Any]
    disclaimer: str


class ModeUpdateRequest(BaseModel):
    mode: Literal["live", "demo"]
