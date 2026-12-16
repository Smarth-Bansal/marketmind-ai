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
  };
  latest_price_date: string | null;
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
}

export interface WatchlistResponse {
  mode: RuntimeMode;
  benchmark: {
    ticker: string;
    latest_date: string | null;
    close: number | null;
    ret_1d: number | null;
    mom_20d: number | null;
    vol_20d: number | null;
  };
  stocks: WatchlistStock[];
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

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) msg = String(errBody.detail);
    } catch {
      // ignore non-json error body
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
};
