"""Pydantic schemas for signals, event studies, Indian transaction costs, and backtesting."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class SignalRowSchema(BaseModel):
    ticker: str
    date: str
    close: float
    adj_close: float
    volume: float
    ret_1d: float | None = None
    mom_5d: float | None = None
    mom_20d: float | None = None
    mom_60d: float | None = None
    rel_mom_20d: float | None = None
    vol_20d: float | None = None
    vol_60d: float | None = None
    abn_vol_ratio: float | None = None
    abn_vol_zscore: float | None = None


class EventStudyPointSchema(BaseModel):
    tau: int
    mean_ar: float | None
    mean_car: float | None
    median_car: float | None
    n_events: int


class HorizonStatSchema(BaseModel):
    horizon: str
    tau_start: int
    tau_end: int
    n_events: int
    mean_car: float | None
    median_car: float | None
    std_car: float | None
    win_rate: float | None
    t_stat: float | None
    p_value: float | None
    wilcoxon_stat: float | None
    wilcoxon_p_value: float | None
    status: Literal["ok", "insufficient_sample"]
    is_significant_5pct: bool | None = None


class SimilarEventSummarySchema(BaseModel):
    event_id: int | None = None
    ticker: str
    company: str
    event_type: str
    direction: str
    published_at_ist: str
    event_trading_date: str | None = None
    key_catalyst: str
    abn_vol_ratio_d0: float | None = None
    car_0_1: float | None = None
    car_0_5: float | None = None


class EventStudyResultSchema(BaseModel):
    target_event_id: int | None = None
    cohort_label: str
    estimation_window: tuple[int, int] = (-120, -11)
    event_window: tuple[int, int] = (-5, 10)
    n_requested: int
    n_valid: int
    excluded_reasons: dict[str, int] = Field(default_factory=dict)
    single_event_alpha: float | None = None
    single_event_beta: float | None = None
    single_event_abn_vol_d0: float | None = None
    single_event_horizons: dict[str, float | None] = Field(default_factory=dict)
    curve: list[EventStudyPointSchema] = Field(default_factory=list)
    horizons: list[HorizonStatSchema] = Field(default_factory=list)
    similar_past_events: list[SimilarEventSummarySchema] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class IndianCostConfigSchema(BaseModel):
    stt_rate: float = Field(default=0.001, ge=0.0, le=0.05)
    stamp_duty_buy_rate: float = Field(default=0.00015, ge=0.0, le=0.05)
    exchange_txn_rate: float = Field(default=0.0000325, ge=0.0, le=0.05)
    sebi_fee_rate: float = Field(default=0.000001, ge=0.0, le=0.01)
    brokerage_rate: float = Field(default=0.0, ge=0.0, le=0.05)
    gst_rate: float = Field(default=0.18, ge=0.0, le=0.50)
    dp_charge_sell_inr: float = Field(default=15.34, ge=0.0, le=500.0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=200.0)


class BacktestRequestSchema(BaseModel):
    min_abn_vol_ratio: float = Field(default=1.5, ge=0.5, le=10.0)
    min_confidence: float = Field(default=0.70, ge=0.0, le=1.0)
    holding_days: int = Field(default=5, ge=1, le=60)
    max_concurrent_positions: int = Field(default=5, ge=1, le=20)
    initial_capital: float = Field(default=1_000_000.0, gt=0.0)
    oos_split_ratio: float = Field(default=0.65, gt=0.1, lt=0.95)
    risk_free_rate_annual: float = Field(default=0.065, ge=0.0, le=0.25)
    allowed_event_types: list[str] = Field(
        default_factory=lambda: ["earnings", "regulation", "m_and_a", "leadership", "sector"]
    )
    stop_loss_pct: float | None = Field(default=None, gt=0.0, le=50.0)
    trailing_activation_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    trailing_drop_pct: float | None = Field(default=None, gt=0.0, le=50.0)
    max_d0_return: float | None = Field(default=None, ge=-0.20, le=0.50)
    costs: IndianCostConfigSchema = Field(default_factory=IndianCostConfigSchema)


class TradeRecordSchema(BaseModel):
    event_id: int | None = None
    ticker: str
    event_type: str
    published_at_ist: str
    event_trading_date: str
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    shares: float
    notional_entry: float
    abn_vol_ratio_d0: float
    confidence: float
    gross_return: float
    total_cost_inr: float
    net_return: float
    net_pnl_inr: float
    split: Literal["in_sample", "out_of_sample"]


class EquityPointSchema(BaseModel):
    date: str
    strategy_equity: float
    benchmark_equity: float
    drawdown: float
    split: Literal["in_sample", "out_of_sample"]


class PeriodMetricsSchema(BaseModel):
    label: str
    start_date: str | None
    end_date: str | None
    n_trades: int
    total_return_gross: float | None
    total_return_net: float | None
    annualized_return_net: float | None
    sharpe_ratio: float | None
    max_drawdown: float | None
    win_rate: float | None
    avg_trade_return_net: float | None
    total_costs_inr: float
    benchmark_return: float | None
    benchmark_max_drawdown: float | None
    excess_return_net: float | None
    status: Literal["ok", "insufficient_sample"]


class BacktestResultSchema(BaseModel):
    params: BacktestRequestSchema
    split_date: str | None
    full_period: PeriodMetricsSchema
    in_sample: PeriodMetricsSchema
    out_of_sample: PeriodMetricsSchema
    equity_curve: list[EquityPointSchema] = Field(default_factory=list)
    trades: list[TradeRecordSchema] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
