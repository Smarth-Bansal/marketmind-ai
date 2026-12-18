export type RuntimeMode = "live" | "demo";

export interface DataSourceLimitInfo {
  adapter_name: string;
  domain: string;
  status: string;
  permits_research_use: boolean;
  limits: string[];
}

export interface RuntimeStatus {
  status: string;
  mode: RuntimeMode;
  is_demo: boolean;
  demo_banner: string | null;
  gemini_configured: boolean;
  gemini_model: string;
  counts: {
    price_bars: number;
    raw_items: number;
    canonical_items: number;
    extracted_events: number;
    processed_canonical_items?: number;
    pending_canonical_items?: number;
  };
  latest_price_date: string | null;
  news_search_active?: boolean;
  backlog_processor_active?: boolean;
  last_news_search_at_ist?: string | null;
  last_backlog_batch_at_ist?: string | null;
  last_backlog_error?: string | null;
  data_sources: DataSourceLimitInfo[];
  disclosures: string[];
}

export interface WatchlistStock {
  ticker: string;
  company_name: string;
  sector: string;
  latest_date: string | null;
  close: number | null;
  ret_1d: number | null;
  mom_5d: number | null;
  mom_20d: number | null;
  mom_60d: number | null;
  rel_mom_20d: number | null;
  vol_20d: number | null;
  abn_vol_ratio: number | null;
  abn_vol_zscore: number | null;
  recent_event_count: number;
  live_price?: number | null;
  live_change_pct?: number | null;
  live_volume?: number | null;
  live_abn_vol_ratio?: number | null;
  live_quote_as_of_ist?: string | null;
}

export interface WatchlistResponse {
  mode: RuntimeMode;
  market_session?: string;
  is_market_open?: boolean;
  live_quotes_updated_at_ist?: string | null;
  benchmark: {
    ticker: string;
    latest_date: string | null;
    close: number | null;
    ret_1d: number | null;
    mom_20d: number | null;
    vol_20d: number | null;
    live_price?: number | null;
    live_change_pct?: number | null;
  };
  stocks: WatchlistStock[];
}

export interface LiveQuotesResponse {
  mode: RuntimeMode;
  market_session: string;
  is_market_open: boolean;
  updated_at_ist: string | null;
  feed_note: string;
  quotes: Record<
    string,
    {
      ticker: string;
      live_price: number;
      prev_close: number | null;
      live_change_pct: number | null;
      live_volume: number;
      quote_date: string;
      fetched_at_ist: string;
    }
  >;
}

export interface LiveRefreshResponse {
  status: "ok" | "skipped_demo" | "error";
  mode: RuntimeMode;
  refreshed_at_ist: string;
  quotes_updated: number;
  new_price_bars: number;
  new_raw_items: number;
  new_events_extracted: number;
  new_relevant_events: number;
  total_extracted_events: number;
  latest_price_date: string | null;
  message: string;
}

export interface LiveSignalGuidanceItem {
  event_id: number;
  ticker: string;
  company: string;
  event_type: string;
  direction: string;
  confidence: number;
  title: string;
  key_catalyst: string;
  source_name: string;
  source_link: string;
  published_at_ist: string;
  event_trading_date: string | null;
  alignment_rule: string | null;
  signal_status:
    | "QUALIFIES_LONG_HYPOTHESIS"
    | "WATCH_VOLUME_UNCONFIRMED"
    | "NEGATIVE_CATALYST_CAUTION"
    | "NEUTRAL_OR_LOW_CONFIDENCE";
  live_price: number | null;
  live_change_pct: number | null;
  ret_1d_d0: number | null;
  abn_vol_ratio_d0: number | null;
  live_abn_vol_ratio: number | null;
  effective_abn_vol_ratio: number | null;
  vol_20d: number | null;
  mom_20d: number | null;
  cohort_n: number;
  cohort_mean_car_0_1: number | null;
  cohort_mean_car_0_5: number | null;
  cohort_win_rate_0_5: number | null;
  cohort_p_value_0_5: number | null;
  cohort_status: "ok" | "insufficient_sample";
  rationale: string;
  risk_flags: string[];
}

export interface LiveSignalsResponse {
  mode: RuntimeMode;
  market_session: string;
  is_market_open: boolean;
  generated_at_ist: string;
  summary_counts: Record<string, number>;
  signals: LiveSignalGuidanceItem[];
  disclaimer: string;
}

export interface TraderRiskConfig {
  capital_inr: number;
  max_loss_pct: number;
  trailing_activation_pct: number;
  trailing_drop_pct: number;
  max_position_pct: number;
  max_holding_days: number;
  exit_on_negative_news: boolean;
  news_lookback_days: number;
  updated_at: string | null;
}

export interface EvaluatedPosition {
  id: number;
  ticker: string;
  company: string;
  quantity: number;
  entry_price: number;
  entry_time_ist: string;
  current_price: number;
  peak_price: number;
  peak_time_ist: string;
  peak_updated: boolean;
  max_loss_pct: number;
  trailing_activation_pct: number;
  trailing_drop_pct: number;
  max_holding_days: number;
  exit_on_negative_news: boolean;
  stop_loss_price: number;
  trailing_activation_price: number;
  trailing_armed: boolean;
  trailing_stop_price: number | null;
  distance_to_stop_loss_pct: number;
  distance_to_trailing_stop_pct: number | null;
  peak_gain_pct: number;
  drop_from_peak_pct: number;
  gross_pnl_inr: number;
  net_pnl_inr: number;
  gross_return_pct: number;
  net_return_pct: number;
  buy_cost_inr: number;
  est_sell_cost_inr: number;
  days_held: number;
  action: string;
  severity: string;
  headline_advice: string;
  reason: string;
  negative_news_headline: string | null;
  event_id: number | null;
  notes: string;
}

export interface ClosedPosition {
  id: number;
  ticker: string;
  company: string;
  quantity: number;
  entry_price: number;
  entry_time_ist: string;
  peak_price: number;
  exit_price: number;
  exit_time_ist: string;
  exit_reason: string;
  realized_net_pnl_inr: number;
  realized_net_return: number;
}

export interface TradeIdea {
  ticker: string;
  company_name: string;
  sector: string;
  setup_status: "BUY_SETUP" | "WATCH_SETUP" | "AVOID_NEGATIVE_NEWS" | "NEUTRAL";
  score: number;
  already_held: boolean;
  live_price: number;
  day_change_pct: number | null;
  abn_vol_ratio: number | null;
  mom_20d: number | null;
  rel_mom_20d: number | null;
  vol_20d: number | null;
  suggested_qty: number;
  stop_loss_price: number;
  trailing_activation_price: number;
  trailing_drop_pct: number;
  max_risk_inr: number;
  entry_timing: string;
  why: string;
  latest_event_id: number | null;
  latest_event_headline: string | null;
  latest_event_direction: string | null;
}

export interface TraderDeskResponse {
  mode: RuntimeMode;
  market_session: string;
  is_market_open: boolean;
  quotes_updated_at_ist: string | null;
  risk_config: TraderRiskConfig;
  portfolio_summary: {
    capital_inr: number;
    open_count: number;
    closed_count: number;
    urgent_sell_count: number;
    profit_lock_armed_count: number;
    invested_inr: number;
    current_value_inr: number;
    unrealized_net_pnl_inr: number;
    realized_net_pnl_inr: number;
    buy_setups_count: number;
  };
  open_positions: EvaluatedPosition[];
  closed_positions: ClosedPosition[];
  trade_ideas: TradeIdea[];
  disclaimer: string;
}

export interface CreatePositionPayload {
  ticker: string;
  quantity: number;
  entry_price?: number;
  max_loss_pct?: number;
  trailing_activation_pct?: number;
  trailing_drop_pct?: number;
  max_holding_days?: number;
  exit_on_negative_news?: boolean;
  event_id?: number | null;
  notes?: string;
}

export interface EventFeedItem {
  id: number;
  raw_item_id: number;
  ticker: string;
  company: string;
  event_type: string;
  direction: string;
  sentiment_label: string;
  sentiment_score: number;
  confidence: number;
  key_catalyst: string;
  title: string;
  source_name: string;
  source_adapter: string;
  source_link: string;
  published_at_ist: string;
  timestamp_precision: string;
  event_trading_date: string | null;
  alignment_rule: string | null;
  ret_1d_d0: number | null;
  abn_vol_ratio_d0: number | null;
}

export interface EventStudyPoint {
  tau: number;
  mean_ar: number | null;
  mean_car: number | null;
  median_car: number | null;
  n_events: number;
}

export interface HorizonStat {
  horizon: string;
  tau_start: number;
  tau_end: number;
  n_events: number;
  mean_car: number | null;
  median_car: number | null;
  std_car: number | null;
  win_rate: number | null;
  t_stat: number | null;
  p_value: number | null;
  wilcoxon_stat: number | null;
  wilcoxon_p_value: number | null;
  status: "ok" | "insufficient_sample";
  is_significant_5pct: boolean | null;
}

export interface SimilarEventSummary {
  event_id: number | null;
  ticker: string;
  company: string;
  event_type: string;
  direction: string;
  published_at_ist: string;
  event_trading_date: string | null;
  key_catalyst: string;
  abn_vol_ratio_d0: number | null;
  car_0_1: number | null;
  car_0_5: number | null;
}

export interface EventStudyResult {
  target_event_id: number | null;
  cohort_label: string;
  estimation_window: [number, number];
  event_window: [number, number];
  n_requested: number;
  n_valid: number;
  excluded_reasons: Record<string, number>;
  single_event_alpha: number | null;
  single_event_beta: number | null;
  single_event_abn_vol_d0: number | null;
  single_event_horizons: Record<string, number | null>;
  curve: EventStudyPoint[];
  horizons: HorizonStat[];
  similar_past_events: SimilarEventSummary[];
  warnings: string[];
}

export interface BacktestParams {
  min_abn_vol_ratio: number;
  min_confidence: number;
  holding_days: number;
  max_concurrent_positions: number;
  initial_capital: number;
  oos_split_ratio: number;
  risk_free_rate_annual: number;
  allowed_event_types: string[];
  stop_loss_pct?: number | null;
  trailing_activation_pct?: number | null;
  trailing_drop_pct?: number | null;
  max_d0_return?: number | null;
  costs: {
    stt_rate: number;
    stamp_duty_buy_rate: number;
    exchange_txn_rate: number;
    sebi_fee_rate: number;
    brokerage_rate: number;
    gst_rate: number;
    dp_charge_sell_inr: number;
    slippage_bps: number;
  };
}

export interface PeriodMetrics {
  label: string;
  start_date: string | null;
  end_date: string | null;
  n_trades: number;
  total_return_gross: number | null;
  total_return_net: number | null;
  annualized_return_net: number | null;
  sharpe_ratio: number | null;
  max_drawdown: number | null;
  win_rate: number | null;
  avg_trade_return_net: number | null;
  total_costs_inr: number;
  benchmark_return: number | null;
  benchmark_max_drawdown: number | null;
  excess_return_net: number | null;
  status: "ok" | "insufficient_sample";
}

export interface EquityPoint {
  date: string;
  strategy_equity: number;
  benchmark_equity: number;
  drawdown: number;
  split: "in_sample" | "out_of_sample";
}

export interface TradeRecord {
  event_id: number | null;
  ticker: string;
  event_type: string;
  published_at_ist: string;
  event_trading_date: string;
  entry_date: string;
  exit_date: string;
  entry_price: number;
  exit_price: number;
  shares: number;
  notional_entry: number;
  abn_vol_ratio_d0: number;
  confidence: number;
  gross_return: number;
  total_cost_inr: number;
  net_return: number;
  net_pnl_inr: number;
  split: "in_sample" | "out_of_sample";
}

export interface BacktestResult {
  params: BacktestParams;
  split_date: string | null;
  full_period: PeriodMetrics;
  in_sample: PeriodMetrics;
  out_of_sample: PeriodMetrics;
  equity_curve: EquityPoint[];
  trades: TradeRecord[];
  warnings: string[];
}

export interface ExplanationResponse {
  event_id: number;
  mode: RuntimeMode;
  model_name: string;
  explanation: {
    headline_summary: string;
    evidence_bullets: string[];
    caveats_and_risks: string[];
    cited_metrics: string[];
  };
  computed_evidence: Record<string, unknown>;
  disclaimer: string;
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method || "GET").toUpperCase();
  const maxAttempts = method === "GET" ? 3 : 1;
  let res: Response | null = null;

  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers || {}),
      },
      cache: "no-store",
    });
    if ((res.status === 429 || res.status >= 502) && attempt + 1 < maxAttempts) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      continue;
    }
    break;
  }

  if (!res || !res.ok) {
    let msg = `HTTP ${res?.status ?? "unknown"}`;
    if (res) {
      try {
        const errBody = await res.json();
        if (errBody?.detail) msg = String(errBody.detail);
      } catch {
        // ignore non-json error body
      }
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const api = {
  getStatus: () => apiFetch<RuntimeStatus>("/api/status"),
  setMode: (mode: RuntimeMode) =>
    apiFetch<{ mode: RuntimeMode }>("/api/mode", {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  getWatchlist: () => apiFetch<WatchlistResponse>("/api/watchlist"),
  getEvents: (params: {
    ticker?: string;
    event_type?: string;
    direction?: string;
    min_confidence?: number;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params.ticker) qs.set("ticker", params.ticker);
    if (params.event_type) qs.set("event_type", params.event_type);
    if (params.direction) qs.set("direction", params.direction);
    if (params.min_confidence !== undefined) qs.set("min_confidence", String(params.min_confidence));
    qs.set("limit", String(params.limit ?? 100));
    return apiFetch<{ mode: RuntimeMode; total: number; events: EventFeedItem[] }>(`/api/events?${qs.toString()}`);
  },
  getEventStudy: (eventId: number) => apiFetch<EventStudyResult>(`/api/events/${eventId}/study`),
  getCohortStudy: (params: { ticker?: string; event_type?: string; direction?: string }) => {
    const qs = new URLSearchParams();
    if (params.ticker) qs.set("ticker", params.ticker);
    if (params.event_type) qs.set("event_type", params.event_type);
    if (params.direction) qs.set("direction", params.direction);
    return apiFetch<EventStudyResult>(`/api/event-study/cohort?${qs.toString()}`);
  },
  runBacktest: (body: Partial<BacktestParams>) =>
    apiFetch<BacktestResult>("/api/backtest/run", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  explainEvent: (eventId: number) =>
    apiFetch<ExplanationResponse>(`/api/explain/${eventId}`, {
      method: "POST",
    }),
  getLiveQuotes: (force = false) => apiFetch<LiveQuotesResponse>(`/api/live/quotes?force=${force ? "true" : "false"}`),
  refreshLiveFeed: (maxExtract = 20, includeGoogleNews = true) =>
    apiFetch<LiveRefreshResponse>(
      `/api/live/refresh?max_extract=${maxExtract}&include_google_news=${includeGoogleNews ? "true" : "false"}`,
      {
        method: "POST",
      },
    ),
  getLiveSignals: (limit = 50, signalStatus?: string) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (signalStatus) qs.set("signal_status", signalStatus);
    return apiFetch<LiveSignalsResponse>(`/api/signals/live?${qs.toString()}`);
  },
  getTraderDesk: () => apiFetch<TraderDeskResponse>("/api/trader/desk"),
  updateRiskConfig: (body: Omit<TraderRiskConfig, "updated_at"> & { apply_to_open: boolean }) =>
    apiFetch<TraderRiskConfig>("/api/trader/risk-config", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  openPosition: (body: CreatePositionPayload) =>
    apiFetch<EvaluatedPosition>("/api/trader/positions", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  closePosition: (positionId: number, body: { exit_price?: number; exit_reason?: string }) =>
    apiFetch<ClosedPosition>(`/api/trader/positions/${positionId}/close`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deletePosition: (positionId: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/trader/positions/${positionId}`, {
      method: "DELETE",
    }),
  clearClosedPositions: () =>
    apiFetch<{ cleared: number }>("/api/trader/positions/closed", {
      method: "DELETE",
    }),
};
