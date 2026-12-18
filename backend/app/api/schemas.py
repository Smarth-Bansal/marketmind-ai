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
    news_search_active: bool = False
    backlog_processor_active: bool = False
    last_news_search_at_ist: str | None = None
    last_backlog_batch_at_ist: str | None = None
    last_backlog_error: str | None = None
    state_storage: str = "local"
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
    live_price: float | None = None
    live_change_pct: float | None = None
    live_volume: float | None = None
    live_abn_vol_ratio: float | None = None
    live_quote_as_of_ist: str | None = None


class WatchlistResponse(BaseModel):
    mode: Literal["live", "demo"]
    market_session: str = "UNKNOWN"
    is_market_open: bool = False
    live_quotes_updated_at_ist: str | None = None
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


class LiveQuotesResponse(BaseModel):
    mode: Literal["live", "demo"]
    market_session: str
    is_market_open: bool
    updated_at_ist: str | None = None
    feed_note: str
    quotes: dict[str, dict[str, Any]] = Field(default_factory=dict)


class LiveRefreshResponse(BaseModel):
    status: Literal["ok", "skipped_demo", "error"]
    mode: Literal["live", "demo"]
    refreshed_at_ist: str
    quotes_updated: int = 0
    new_price_bars: int = 0
    new_raw_items: int = 0
    new_events_extracted: int = 0
    new_relevant_events: int = 0
    total_extracted_events: int = 0
    latest_price_date: str | None = None
    message: str


class LiveSignalGuidanceItem(BaseModel):
    event_id: int
    ticker: str
    company: str
    event_type: str
    direction: str
    confidence: float
    title: str
    key_catalyst: str
    source_name: str
    source_link: str
    published_at_ist: str
    event_trading_date: str | None = None
    alignment_rule: str | None = None
    signal_status: str
    live_price: float | None = None
    live_change_pct: float | None = None
    ret_1d_d0: float | None = None
    abn_vol_ratio_d0: float | None = None
    live_abn_vol_ratio: float | None = None
    effective_abn_vol_ratio: float | None = None
    vol_20d: float | None = None
    mom_20d: float | None = None
    cohort_n: int = 0
    cohort_mean_car_0_1: float | None = None
    cohort_mean_car_0_5: float | None = None
    cohort_win_rate_0_5: float | None = None
    cohort_p_value_0_5: float | None = None
    cohort_status: str = "insufficient_sample"
    rationale: str
    risk_flags: list[str] = Field(default_factory=list)


class LiveSignalsResponse(BaseModel):
    mode: Literal["live", "demo"]
    market_session: str
    is_market_open: bool
    generated_at_ist: str
    summary_counts: dict[str, int] = Field(default_factory=dict)
    signals: list[LiveSignalGuidanceItem] = Field(default_factory=list)
    disclaimer: str


class TraderRiskConfigSchema(BaseModel):
    capital_inr: float = Field(default=100000.0, gt=0)
    max_loss_pct: float = Field(default=3.0, gt=0, le=50.0)
    trailing_activation_pct: float = Field(default=2.0, ge=0, le=100.0)
    trailing_drop_pct: float = Field(default=1.5, gt=0, le=50.0)
    max_position_pct: float = Field(default=20.0, gt=0, le=100.0)
    max_holding_days: int = Field(default=10, ge=1, le=365)
    exit_on_negative_news: bool = True
    news_lookback_days: int = Field(default=3, ge=1, le=30)
    updated_at: str | None = None


class TraderRiskConfigUpdateRequest(BaseModel):
    capital_inr: float = Field(default=100000.0, gt=0)
    max_loss_pct: float = Field(default=3.0, gt=0, le=50.0)
    trailing_activation_pct: float = Field(default=2.0, ge=0, le=100.0)
    trailing_drop_pct: float = Field(default=1.5, gt=0, le=50.0)
    max_position_pct: float = Field(default=20.0, gt=0, le=100.0)
    max_holding_days: int = Field(default=10, ge=1, le=365)
    exit_on_negative_news: bool = True
    news_lookback_days: int = Field(default=3, ge=1, le=30)
    apply_to_open: bool = True


class CreatePositionRequest(BaseModel):
    ticker: str
    quantity: float = Field(gt=0)
    entry_price: float | None = Field(default=None, gt=0)
    max_loss_pct: float | None = Field(default=None, gt=0, le=50.0)
    trailing_activation_pct: float | None = Field(default=None, ge=0, le=100.0)
    trailing_drop_pct: float | None = Field(default=None, gt=0, le=50.0)
    max_holding_days: int | None = Field(default=None, ge=1, le=365)
    exit_on_negative_news: bool | None = None
    event_id: int | None = None
    notes: str = ""


class ClosePositionRequest(BaseModel):
    exit_price: float | None = Field(default=None, gt=0)
    exit_reason: str = "MANUAL_EXIT"


class EvaluatedPositionResponse(BaseModel):
    id: int
    ticker: str
    company: str
    quantity: float
    entry_price: float
    entry_time_ist: str
    current_price: float
    peak_price: float
    peak_time_ist: str
    peak_updated: bool = False
    max_loss_pct: float
    trailing_activation_pct: float
    trailing_drop_pct: float
    max_holding_days: int
    exit_on_negative_news: bool
    stop_loss_price: float
    trailing_activation_price: float
    trailing_armed: bool
    trailing_stop_price: float | None = None
    distance_to_stop_loss_pct: float
    distance_to_trailing_stop_pct: float | None = None
    peak_gain_pct: float
    drop_from_peak_pct: float
    gross_pnl_inr: float
    net_pnl_inr: float
    gross_return_pct: float
    net_return_pct: float
    buy_cost_inr: float
    est_sell_cost_inr: float
    days_held: int
    action: str
    severity: str
    headline_advice: str
    reason: str
    negative_news_headline: str | None = None
    event_id: int | None = None
    notes: str = ""


class ClosedPositionResponse(BaseModel):
    id: int
    ticker: str
    company: str
    quantity: float
    entry_price: float
    entry_time_ist: str
    peak_price: float
    exit_price: float
    exit_time_ist: str
    exit_reason: str
    realized_net_pnl_inr: float
    realized_net_return: float


class TradeIdeaResponse(BaseModel):
    ticker: str
    company_name: str
    sector: str
    setup_status: str
    score: float
    already_held: bool
    live_price: float
    day_change_pct: float | None = None
    abn_vol_ratio: float | None = None
    mom_20d: float | None = None
    rel_mom_20d: float | None = None
    vol_20d: float | None = None
    suggested_qty: int
    stop_loss_price: float
    trailing_activation_price: float
    trailing_drop_pct: float
    max_risk_inr: float
    entry_timing: str
    why: str
    latest_event_id: int | None = None
    latest_event_headline: str | None = None
    latest_event_direction: str | None = None


class TraderDeskResponse(BaseModel):
    mode: Literal["live", "demo"]
    market_session: str
    is_market_open: bool
    quotes_updated_at_ist: str | None = None
    risk_config: TraderRiskConfigSchema
    portfolio_summary: dict[str, Any] = Field(default_factory=dict)
    open_positions: list[EvaluatedPositionResponse] = Field(default_factory=list)
    closed_positions: list[ClosedPositionResponse] = Field(default_factory=list)
    trade_ideas: list[TradeIdeaResponse] = Field(default_factory=list)
    disclaimer: str
