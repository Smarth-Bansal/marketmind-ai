"""Service layer bridging SQLite/Parquet storage, demo snapshot replay, quant engine, and Gemini."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import pandas as pd

from app.adapters.base import RawResponseCache
from app.adapters.demo_replay import DemoReplayMarketAdapter, DemoReplayNewsAdapter
from app.adapters.financial_rss import IndianFinancialRssAdapter
from app.adapters.google_news_rss import GoogleNewsRssAdapter
from app.adapters.nse_rss import NSERssFilingsAdapter
from app.adapters.yahoo_prices import YFinanceAdapter, get_nse_market_session
from app.api.schemas import (
    ClosedPositionResponse,
    ClosePositionRequest,
    CreatePositionRequest,
    EvaluatedPositionResponse,
    EventFeedItemResponse,
    EventsListResponse,
    ExplanationResponse,
    LiveQuotesResponse,
    LiveRefreshResponse,
    LiveSignalGuidanceItem,
    LiveSignalsResponse,
    RuntimeStatusResponse,
    TradeIdeaResponse,
    TraderDeskResponse,
    TraderRiskConfigSchema,
    TraderRiskConfigUpdateRequest,
    WatchlistResponse,
    WatchlistRowResponse,
)
from app.config import Settings, get_settings
from app.db import (
    get_connection,
    init_db,
    load_prices_parquet,
    save_prices_parquet,
    seed_cache_from_demo_snapshot,
    upsert_raw_items,
)
from app.extraction.gemini_client import GeminiResearchClient
from app.extraction.pipeline import run_extraction_pipeline
from app.quant.backtest import StrategyCandidateEvent, run_backtest
from app.quant.calendar import NSETradingCalendar, align_event_to_trading_day
from app.quant.costs import calculate_buy_cost_inr, calculate_sell_cost_inr
from app.quant.event_study import EventStudyInputEvent, run_event_study
from app.quant.guidance import build_live_signal_guidance
from app.quant.risk_manager import build_trade_ideas, evaluate_position, is_severe_negative_event
from app.quant.signals import compute_daily_signals
from app.schemas.events import GroundedExplanationLLM
from app.schemas.quant import BacktestRequestSchema, BacktestResultSchema, EventStudyResultSchema, IndianCostConfigSchema
from app.storage_gcs import trigger_async_backup
from app.watchlist import BENCHMARK_TICKER, BENCHMARK_YAHOO_SYMBOL, WATCHLIST, WATCHLIST_BY_TICKER

IST = ZoneInfo("Asia/Kolkata")

DISCLOSURES = [
    "Research tool only — NOT investment advice or stock recommendations.",
    "Survivorship bias: Watchlist contains 20 current NIFTY 50 large caps, excluding delisted or demoted firms.",
    "Look-ahead protection: Post-close (>= 15:30 IST) and coarse historical items shift to the next NSE trading session; strategy entries occur at Open[D0+1] after D0 volume confirmation.",
    "Gemini only interprets text and summarizes pre-computed Python metrics; all returns, statistics, and backtests are deterministic.",
]


class MarketMindService:
    """Stateless-friendly research service reading SQLite/Parquet (or Demo Snapshot)."""

    def __init__(self, settings: Settings | None = None, explainer: Any | None = None) -> None:
        self.settings = settings or get_settings()
        self.mode: Literal["live", "demo"] = self.settings.marketmind_mode
        self._explainer = explainer
        self._initialized_db_key: tuple[str, int] | None = None
        self._prices_cache_key: tuple[str, int, int] | None = None
        self._prices_cache_df: pd.DataFrame | None = None
        self._signals_cache_df: pd.DataFrame | None = None
        self._signals_ret_vol_map: dict[tuple[str, str], tuple[float | None, float | None]] = {}
        self._latest_signals_by_ticker: dict[str, dict[str, Any]] = {}
        self._trailing_vol_mean_by_ticker: dict[str, float] = {}
        self._latest_close_high_by_ticker: dict[str, tuple[float, float]] = {}
        self._backtest_cache: dict[tuple[Any, ...], BacktestResultSchema] = {}
        self._refresh_lock = threading.Lock()
        self._quotes_lock = threading.Lock()
        self._extract_lock = threading.Lock()
        self._live_quotes: dict[str, dict[str, Any]] = {}
        self._live_quotes_updated_at_ist: str | None = None
        self._live_quotes_monotonic: float = 0.0
        self._last_news_search_at_ist: str | None = None
        self._last_backlog_batch_at_ist: str | None = None
        self._last_backlog_error: str | None = None
        self._news_search_active: bool = False
        self._backlog_processor_active: bool = False
        if os.environ.get("VERCEL") and not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                seed_cache_from_demo_snapshot(self.settings)
            except Exception:
                pass

    def _invalidate_market_caches(self) -> None:
        self._prices_cache_key = None
        self._prices_cache_df = None
        self._signals_cache_df = None
        self._signals_ret_vol_map = {}
        self._latest_signals_by_ticker = {}
        self._trailing_vol_mean_by_ticker = {}
        self._latest_close_high_by_ticker = {}
        self._backtest_cache = {}

    def set_mode(self, mode: Literal["live", "demo"]) -> Literal["live", "demo"]:
        self.mode = mode
        self._invalidate_market_caches()
        return self.mode

    def _effective_mode(self) -> tuple[Literal["live", "demo"], str | None]:
        if self.mode == "demo":
            return "demo", "DEMO MODE: Replaying cached real market data, NSE filings, and headlines."
        if not self.settings.parquet_file.exists() or not self.settings.db_file.exists():
            if (self.settings.demo_snapshot_path / "prices.parquet").exists():
                return "demo", "LIVE CACHE MISSING — Automatically replaying DEMO MODE cached real snapshot."
        return "live", None

    def _load_prices_and_signals(self) -> tuple[pd.DataFrame, pd.DataFrame, Literal["live", "demo"]]:
        eff_mode, _ = self._effective_mode()
        pq_path = (
            self.settings.demo_snapshot_path / "prices.parquet"
            if eff_mode == "demo" and (self.settings.demo_snapshot_path / "prices.parquet").exists()
            else self.settings.parquet_file
        )
        try:
            st = pq_path.stat()
            cache_key = (str(pq_path), st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            cache_key = (str(pq_path), 0, 0)

        if (
            self._prices_cache_key == cache_key
            and self._prices_cache_df is not None
            and self._signals_cache_df is not None
        ):
            return self._prices_cache_df, self._signals_cache_df, eff_mode

        prices_df = load_prices_parquet(pq_path)
        signals_df = compute_daily_signals(prices_df, benchmark_ticker=BENCHMARK_TICKER)

        ret_vol_map: dict[tuple[str, str], tuple[float | None, float | None]] = {}
        latest_by_ticker: dict[str, dict[str, Any]] = {}
        trailing_vol_mean: dict[str, float] = {}
        latest_close_high: dict[str, tuple[float, float]] = {}

        if not prices_df.empty:
            px_sorted = prices_df.sort_values(["ticker", "date"])
            for rec in px_sorted.groupby("ticker", as_index=False).last().to_dict("records"):
                c_val = rec.get("close")
                h_val = rec.get("high")
                if c_val is not None and pd.notna(c_val):
                    high_f = float(h_val) if h_val is not None and pd.notna(h_val) else float(c_val)
                    latest_close_high[str(rec["ticker"])] = (float(c_val), high_f)

        if not signals_df.empty:
            t_arr = signals_df["ticker"].to_numpy()
            d_arr = signals_df["date"].to_numpy()
            r1_arr = signals_df["ret_1d"].to_numpy()
            av_arr = signals_df["abn_vol_ratio"].to_numpy()
            for t_val, d_val, r1_val, av_val in zip(t_arr, d_arr, r1_arr, av_arr):
                r1 = None if pd.isna(r1_val) else float(r1_val)
                av = None if pd.isna(av_val) else float(av_val)
                ret_vol_map[(str(t_val), str(d_val))] = (r1, av)

            sig_sorted = signals_df.sort_values("date")
            for rec in sig_sorted.groupby("ticker", as_index=False).last().to_dict("records"):
                latest_by_ticker[str(rec["ticker"])] = rec
            for ticker_k, grp in sig_sorted.groupby("ticker", sort=False):
                m = grp["volume"].astype(float).shift(1).rolling(20, min_periods=15).mean().dropna()
                if not m.empty and float(m.iloc[-1]) > 0:
                    trailing_vol_mean[str(ticker_k)] = float(m.iloc[-1])

        self._prices_cache_key = cache_key
        self._prices_cache_df = prices_df
        self._signals_cache_df = signals_df
        self._signals_ret_vol_map = ret_vol_map
        self._latest_signals_by_ticker = latest_by_ticker
        self._trailing_vol_mean_by_ticker = trailing_vol_mean
        self._latest_close_high_by_ticker = latest_close_high
        self._backtest_cache = {}
        return prices_df, signals_df, eff_mode

    def _get_conn(self) -> sqlite3.Connection:
        db_path = self.settings.db_file
        try:
            st = db_path.stat()
            db_key: tuple[str, int] | None = (str(db_path), st.st_ino)
        except FileNotFoundError:
            db_key = None
        if db_key is None or self._initialized_db_key != db_key:
            init_db(self.settings)
            st = db_path.stat()
            self._initialized_db_key = (str(db_path), st.st_ino)
        return get_connection(db_path)

    def _load_extracted_events(self, eff_mode: Literal["live", "demo"], prices_df: pd.DataFrame) -> list[dict[str, Any]]:
        if eff_mode == "demo":
            demo_ev_file = self.settings.demo_snapshot_path / "extracted_events.json"
            if demo_ev_file.exists():
                rows = json.loads(demo_ev_file.read_text(encoding="utf-8"))
                return self._ensure_aligned_dicts(rows, prices_df)

        conn = self._get_conn()
        try:
            rows = conn.execute(
                """
                SELECT e.*, r.source_name, r.source_adapter, r.title, r.url, r.timestamp_precision
                FROM extracted_events e
                JOIN raw_items r ON r.id = e.raw_item_id
                WHERE e.is_relevant_corporate_event = 1
                ORDER BY e.published_at_ist DESC, e.id DESC
                """
            ).fetchall()
            return self._ensure_aligned_dicts([dict(r) for r in rows], prices_df)
        finally:
            conn.close()

    def _ensure_aligned_dicts(self, rows: list[dict[str, Any]], prices_df: pd.DataFrame) -> list[dict[str, Any]]:
        if not rows or prices_df.empty:
            return rows
        if not any(not row.get("event_trading_date") for row in rows):
            return rows
        calendar = NSETradingCalendar.from_prices_df(prices_df, benchmark_ticker=BENCHMARK_TICKER)
        for row in rows:
            if not row.get("event_trading_date"):
                d0, rule = align_event_to_trading_day(
                    row["published_at_ist"],
                    calendar=calendar,
                    timestamp_precision=row.get("timestamp_precision", "exact"),
                    market_cutoff_ist=self.settings.market_cutoff_ist,
                )
                row["event_trading_date"] = d0
                row["alignment_rule"] = rule
        return rows

    def get_status(self) -> RuntimeStatusResponse:
        prices_df, _, eff_mode = self._load_prices_and_signals()
        _, banner = self._effective_mode()
        conn = self._get_conn()
        try:
            raw_cnt = conn.execute("SELECT COUNT(*) FROM raw_items").fetchone()[0]
            can_cnt = conn.execute("SELECT COUNT(*) FROM raw_items WHERE is_canonical = 1 AND ticker IS NOT NULL").fetchone()[0]
            ev_cnt = conn.execute("SELECT COUNT(*) FROM extracted_events WHERE is_relevant_corporate_event = 1").fetchone()[0]
            processed_cnt = conn.execute(
                """
                SELECT COUNT(*) FROM raw_items r
                JOIN extracted_events e ON e.raw_item_id = r.id
                WHERE r.is_canonical = 1 AND r.ticker IS NOT NULL
                """
            ).fetchone()[0]
            pending_cnt = max(0, int(can_cnt) - int(processed_cnt))
        finally:
            conn.close()

        if eff_mode == "demo":
            demo_items = self.settings.demo_snapshot_path / "raw_items.json"
            demo_evs = self.settings.demo_snapshot_path / "extracted_events.json"
            if demo_items.exists():
                raw_cnt = len(json.loads(demo_items.read_text(encoding="utf-8")))
            if demo_evs.exists():
                ev_cnt = sum(1 for x in json.loads(demo_evs.read_text(encoding="utf-8")) if x.get("is_relevant_corporate_event"))
            sources = [
                DemoReplayMarketAdapter(self.settings.demo_snapshot_path).source_info(),
                DemoReplayNewsAdapter(self.settings.demo_snapshot_path).source_info(),
            ]
        else:
            sources = [
                YFinanceAdapter().source_info(),
                NSERssFilingsAdapter().source_info(),
                GoogleNewsRssAdapter().source_info(),
                IndianFinancialRssAdapter().source_info(),
            ]

        latest_date = None if prices_df.empty else str(prices_df["date"].max())
        return RuntimeStatusResponse(
            status="ok",
            mode=eff_mode,
            is_demo=(eff_mode == "demo"),
            demo_banner=banner,
            gemini_configured=bool(self.settings.gemini_api_key),
            gemini_model=self.settings.gemini_model,
            counts={
                "price_bars": int(len(prices_df)),
                "raw_items": int(raw_cnt),
                "canonical_items": int(can_cnt),
                "extracted_events": int(ev_cnt),
                "processed_canonical_items": int(processed_cnt),
                "pending_canonical_items": int(pending_cnt),
            },
            latest_price_date=latest_date,
            news_search_active=self._news_search_active and eff_mode == "live",
            backlog_processor_active=self._backlog_processor_active and eff_mode == "live",
            last_news_search_at_ist=self._last_news_search_at_ist,
            last_backlog_batch_at_ist=self._last_backlog_batch_at_ist,
            last_backlog_error=self._last_backlog_error,
            state_storage=f"gcs://{self.settings.gcs_state_bucket}" if self.settings.gcs_state_bucket else "local",
            data_sources=sources,
            disclosures=DISCLOSURES,
        )

    def get_watchlist(self) -> WatchlistResponse:
        prices_df, _, eff_mode = self._load_prices_and_signals()
        session_label, is_open = get_nse_market_session()
        event_counts: dict[str, int] = {}
        if eff_mode == "demo":
            events = self._load_extracted_events(eff_mode, prices_df)
            for ev in events:
                t = ev["ticker"]
                event_counts[t] = event_counts.get(t, 0) + 1
        else:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT ticker, COUNT(*) AS cnt FROM extracted_events WHERE is_relevant_corporate_event = 1 GROUP BY ticker"
                ).fetchall()
                event_counts = {str(r["ticker"]): int(r["cnt"]) for r in rows}
            finally:
                conn.close()

        latest_by_ticker = self._latest_signals_by_ticker
        trailing_vol_mean = self._trailing_vol_mean_by_ticker

        def _clean(v: Any) -> float | None:
            if v is None or pd.isna(v):
                return None
            return float(v)

        quotes = self._live_quotes if eff_mode == "live" else {}

        bench_row = latest_by_ticker.get(BENCHMARK_TICKER, {})
        bench_q = quotes.get(BENCHMARK_TICKER, {})
        benchmark = {
            "ticker": BENCHMARK_TICKER,
            "latest_date": bench_row.get("date"),
            "close": _clean(bench_row.get("close")),
            "ret_1d": _clean(bench_row.get("ret_1d")),
            "mom_20d": _clean(bench_row.get("mom_20d")),
            "vol_20d": _clean(bench_row.get("vol_20d")),
            "live_price": bench_q.get("live_price"),
            "live_change_pct": bench_q.get("live_change_pct"),
        }

        stocks: list[WatchlistRowResponse] = []
        for s in WATCHLIST:
            row = latest_by_ticker.get(s.ticker, {})
            q = quotes.get(s.ticker, {})
            live_vol = q.get("live_volume")
            base_vol = trailing_vol_mean.get(s.ticker)
            live_abn = (float(live_vol) / base_vol) if (live_vol is not None and base_vol) else None
            stocks.append(
                WatchlistRowResponse(
                    ticker=s.ticker,
                    company_name=s.company_name,
                    sector=s.sector,
                    latest_date=row.get("date"),
                    close=_clean(row.get("close")),
                    ret_1d=_clean(row.get("ret_1d")),
                    mom_5d=_clean(row.get("mom_5d")),
                    mom_20d=_clean(row.get("mom_20d")),
                    mom_60d=_clean(row.get("mom_60d")),
                    rel_mom_20d=_clean(row.get("rel_mom_20d")),
                    vol_20d=_clean(row.get("vol_20d")),
                    abn_vol_ratio=_clean(row.get("abn_vol_ratio")),
                    abn_vol_zscore=_clean(row.get("abn_vol_zscore")),
                    recent_event_count=event_counts.get(s.ticker, 0),
                    live_price=q.get("live_price"),
                    live_change_pct=q.get("live_change_pct"),
                    live_volume=live_vol,
                    live_abn_vol_ratio=live_abn,
                    live_quote_as_of_ist=q.get("fetched_at_ist"),
                )
            )
        return WatchlistResponse(
            mode=eff_mode,
            market_session=session_label,
            is_market_open=is_open,
            live_quotes_updated_at_ist=self._live_quotes_updated_at_ist if eff_mode == "live" else None,
            benchmark=benchmark,
            stocks=stocks,
        )

    def list_events(
        self,
        ticker: str | None = None,
        event_type: str | None = None,
        direction: str | None = None,
        min_confidence: float = 0.0,
        limit: int = 50,
        offset: int = 0,
    ) -> EventsListResponse:
        prices_df, _, eff_mode = self._load_prices_and_signals()
        sig_map = self._signals_ret_vol_map

        if eff_mode == "demo":
            events = self._load_extracted_events(eff_mode, prices_df)
            filtered = [
                ev
                for ev in events
                if (not ticker or ev["ticker"] == ticker.upper())
                and (not event_type or ev["event_type"] == event_type)
                and (not direction or ev["direction"] == direction)
                and float(ev.get("confidence", 0.0)) >= min_confidence
            ]
            total = len(filtered)
            page_rows = filtered[offset : offset + limit]
        else:
            clauses = ["e.is_relevant_corporate_event = 1"]
            params: list[Any] = []
            if ticker:
                clauses.append("e.ticker = ?")
                params.append(ticker.upper())
            if event_type:
                clauses.append("e.event_type = ?")
                params.append(event_type)
            if direction:
                clauses.append("e.direction = ?")
                params.append(direction)
            if min_confidence > 0.0:
                clauses.append("e.confidence >= ?")
                params.append(float(min_confidence))
            where_sql = " AND ".join(clauses)

            conn = self._get_conn()
            try:
                total = int(
                    conn.execute(f"SELECT COUNT(*) FROM extracted_events e WHERE {where_sql}", params).fetchone()[0]
                )
                rows = conn.execute(
                    f"""
                    SELECT e.*, r.source_name, r.source_adapter, r.title, r.url, r.timestamp_precision
                    FROM extracted_events e
                    JOIN raw_items r ON r.id = e.raw_item_id
                    WHERE {where_sql}
                    ORDER BY e.published_at_ist DESC, e.id DESC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, int(limit), int(offset)],
                ).fetchall()
            finally:
                conn.close()
            page_rows = self._ensure_aligned_dicts([dict(r) for r in rows], prices_df)

        items: list[EventFeedItemResponse] = []
        for ev in page_rows:
            d0 = ev.get("event_trading_date")
            r1, av = sig_map.get((ev["ticker"], d0), (None, None)) if d0 else (None, None)
            items.append(
                EventFeedItemResponse(
                    id=int(ev["id"]),
                    raw_item_id=int(ev["raw_item_id"]),
                    ticker=ev["ticker"],
                    company=ev["company"],
                    event_type=ev["event_type"],
                    direction=ev["direction"],
                    sentiment_label=ev["sentiment_label"],
                    sentiment_score=float(ev["sentiment_score"]),
                    confidence=float(ev["confidence"]),
                    key_catalyst=ev["key_catalyst"],
                    title=ev.get("title", ev["key_catalyst"]),
                    source_name=ev.get("source_name", ""),
                    source_adapter=ev.get("source_adapter", ""),
                    source_link=ev.get("source_link", ""),
                    published_at_ist=ev["published_at_ist"],
                    timestamp_precision=ev.get("timestamp_precision", "exact"),
                    event_trading_date=d0,
                    alignment_rule=ev.get("alignment_rule"),
                    ret_1d_d0=r1,
                    abn_vol_ratio_d0=av,
                )
            )
        return EventsListResponse(mode=eff_mode, total=total, events=items)

    def _to_es_inputs(self, rows: list[dict[str, Any]]) -> list[EventStudyInputEvent]:
        return [
            EventStudyInputEvent(
                event_id=int(r["id"]),
                ticker=r["ticker"],
                company=r["company"],
                event_type=r["event_type"],
                direction=r["direction"],
                published_at_ist=r["published_at_ist"],
                event_trading_date=r.get("event_trading_date"),
                key_catalyst=r["key_catalyst"],
                confidence=float(r["confidence"]),
            )
            for r in rows
        ]

    def get_event_study_for_event(self, event_id: int) -> EventStudyResultSchema:
        prices_df, signals_df, eff_mode = self._load_prices_and_signals()
        events = self._load_extracted_events(eff_mode, prices_df)
        target_row = next((e for e in events if int(e["id"]) == event_id), None)
        if target_row is None:
            raise KeyError(f"Event {event_id} not found.")

        target_input = self._to_es_inputs([target_row])[0]
        cohort_rows = [
            e
            for e in events
            if e["event_type"] == target_row["event_type"] and e["direction"] == target_row["direction"]
        ]
        cohort_inputs = self._to_es_inputs(cohort_rows)
        label = f"{target_row['event_type']} ({target_row['direction']})"
        return run_event_study(
            cohort_inputs,
            prices_df=prices_df,
            signals_df=signals_df,
            target_event=target_input,
            cohort_label=label,
            benchmark_ticker=BENCHMARK_TICKER,
        )

    def get_cohort_event_study(
        self,
        ticker: str | None = None,
        event_type: str | None = None,
        direction: str | None = None,
    ) -> EventStudyResultSchema:
        prices_df, signals_df, eff_mode = self._load_prices_and_signals()
        events = self._load_extracted_events(eff_mode, prices_df)
        filtered = [
            e
            for e in events
            if (not ticker or e["ticker"] == ticker.upper())
            and (not event_type or e["event_type"] == event_type)
            and (not direction or e["direction"] == direction)
        ]
        label_parts = [p for p in (ticker, event_type, direction) if p]
        label = " / ".join(label_parts) if label_parts else "All Relevant Events"
        return run_event_study(
            self._to_es_inputs(filtered),
            prices_df=prices_df,
            signals_df=signals_df,
            cohort_label=label,
            benchmark_ticker=BENCHMARK_TICKER,
        )

    def run_strategy_backtest(self, req: BacktestRequestSchema) -> BacktestResultSchema:
        prices_df, signals_df, eff_mode = self._load_prices_and_signals()
        if eff_mode == "demo":
            ev_sig = (0, 0)
        else:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt, COALESCE(MAX(id), 0) AS max_id FROM extracted_events WHERE is_relevant_corporate_event = 1"
                ).fetchone()
                ev_sig = (int(row["cnt"]), int(row["max_id"]))
            finally:
                conn.close()

        cache_key = (eff_mode, req.model_dump_json(), self._prices_cache_key, ev_sig)
        cached = self._backtest_cache.get(cache_key)
        if cached is not None:
            return cached

        events = self._load_extracted_events(eff_mode, prices_df)
        candidates = [
            StrategyCandidateEvent(
                event_id=int(e["id"]),
                ticker=e["ticker"],
                event_type=e["event_type"],
                direction=e["direction"],
                confidence=float(e["confidence"]),
                published_at_ist=e["published_at_ist"],
                event_trading_date=e.get("event_trading_date"),
            )
            for e in events
        ]
        result = run_backtest(
            candidates,
            prices_df=prices_df,
            signals_df=signals_df,
            params=req,
            benchmark_ticker=BENCHMARK_TICKER,
        )
        if len(self._backtest_cache) >= 16:
            oldest_key = next(iter(self._backtest_cache))
            self._backtest_cache.pop(oldest_key, None)
        self._backtest_cache[cache_key] = result
        return result

    def explain_event(self, event_id: int) -> ExplanationResponse:
        prices_df, signals_df, eff_mode = self._load_prices_and_signals()
        events = self._load_extracted_events(eff_mode, prices_df)
        target = next((e for e in events if int(e["id"]) == event_id), None)
        if target is None:
            raise KeyError(f"Event {event_id} not found.")

        study = self.get_event_study_for_event(event_id)
        backtest = self.run_strategy_backtest(BacktestRequestSchema())

        d0 = target.get("event_trading_date")
        sig_row = {}
        if d0 and not signals_df.empty:
            m = signals_df[(signals_df["ticker"] == target["ticker"]) & (signals_df["date"] == d0)]
            if not m.empty:
                raw_dict = m.iloc[0].to_dict()
                sig_row = {
                    k: (None if pd.isna(v) else round(float(v), 4))
                    for k, v in raw_dict.items()
                    if k in ("ret_1d", "mom_5d", "mom_20d", "rel_mom_20d", "vol_20d", "abn_vol_ratio", "abn_vol_zscore")
                }

        computed_evidence = {
            "event": {
                "id": event_id,
                "ticker": target["ticker"],
                "company": target["company"],
                "event_type": target["event_type"],
                "direction": target["direction"],
                "confidence": target["confidence"],
                "published_at_ist": target["published_at_ist"],
                "event_trading_date": d0,
                "alignment_rule": target.get("alignment_rule"),
                "key_catalyst": target["key_catalyst"],
            },
            "d0_signals": sig_row,
            "event_study": {
                "cohort_label": study.cohort_label,
                "n_valid": study.n_valid,
                "single_event_alpha": study.single_event_alpha,
                "single_event_beta": study.single_event_beta,
                "single_event_horizons": study.single_event_horizons,
                "cohort_horizons": [h.model_dump() for h in study.horizons],
                "n_similar_prior_events": len(study.similar_past_events),
                "warnings": study.warnings,
            },
            "strategy_backtest_summary": {
                "n_trades": backtest.full_period.n_trades,
                "full_net_return": backtest.full_period.total_return_net,
                "full_max_drawdown": backtest.full_period.max_drawdown,
                "benchmark_return": backtest.full_period.benchmark_return,
                "in_sample_net_return": backtest.in_sample.total_return_net,
                "out_of_sample_net_return": backtest.out_of_sample.total_return_net,
                "oos_n_trades": backtest.out_of_sample.n_trades,
            },
        }

        explainer = self._explainer or GeminiResearchClient(settings=self.settings)
        explanation: GroundedExplanationLLM = explainer.explain_bundle(computed_evidence)
        return ExplanationResponse(
            event_id=event_id,
            mode=eff_mode,
            model_name=self.settings.gemini_model,
            explanation=explanation,
            computed_evidence=computed_evidence,
            disclaimer=DISCLOSURES[0],
        )

    def refresh_live_quotes(self, force: bool = False) -> LiveQuotesResponse:
        """Fetch latest Yahoo Finance session/intraday quotes for the 20-stock NSE watchlist + Nifty 50."""
        eff_mode, _ = self._effective_mode()
        session_label, is_open = get_nse_market_session()
        if eff_mode == "demo":
            return LiveQuotesResponse(
                mode="demo",
                market_session=session_label,
                is_market_open=is_open,
                updated_at_ist=None,
                feed_note="Demo Replay Mode active — displaying cached historical snapshot without live Yahoo Finance polling.",
                quotes={},
            )

        with self._quotes_lock:
            now_mono = time.monotonic()
            if force or not self._live_quotes or (now_mono - self._live_quotes_monotonic) >= 14.0:
                symbols = {s.ticker: s.yahoo_symbol for s in WATCHLIST}
                symbols[BENCHMARK_TICKER] = BENCHMARK_YAHOO_SYMBOL
                try:
                    fetched = YFinanceAdapter().fetch_live_quotes(symbols)
                    if fetched:
                        self._live_quotes = fetched
                        self._live_quotes_updated_at_ist = datetime.now(IST).isoformat(timespec="seconds")
                        self._live_quotes_monotonic = time.monotonic()
                        conn = self._get_conn()
                        try:
                            self._update_open_positions_peaks(conn)
                        finally:
                            conn.close()
                except Exception:
                    pass

        return LiveQuotesResponse(
            mode=eff_mode,
            market_session=session_label,
            is_market_open=is_open,
            updated_at_ist=self._live_quotes_updated_at_ist,
            feed_note="Yahoo Finance unofficial feed (may lag ~15 min intraday; personal/research use only).",
            quotes=self._live_quotes,
        )

    def _align_unaligned_events(self, conn: sqlite3.Connection, prices_df: pd.DataFrame) -> int:
        if prices_df.empty:
            return 0
        calendar = NSETradingCalendar.from_prices_df(prices_df, benchmark_ticker=BENCHMARK_TICKER)
        unaligned = conn.execute(
            """
            SELECT e.id, e.published_at_ist, r.timestamp_precision
            FROM extracted_events e
            JOIN raw_items r ON r.id = e.raw_item_id
            WHERE e.event_trading_date IS NULL
            """
        ).fetchall()
        for ev in unaligned:
            d0, rule = align_event_to_trading_day(
                ev["published_at_ist"],
                calendar=calendar,
                timestamp_precision=ev["timestamp_precision"],
                market_cutoff_ist=self.settings.market_cutoff_ist,
            )
            conn.execute(
                "UPDATE extracted_events SET event_trading_date = ?, alignment_rule = ? WHERE id = ?",
                (d0, rule, ev["id"]),
            )
        if unaligned:
            conn.commit()
        return len(unaligned)

    def refresh_live_feed(self, max_extract: int = 20, include_google_news: bool = True) -> LiveRefreshResponse:
        """Refresh live quotes, recent daily OHLCV bars, rolling NSE/Financial/Google News RSS, and extract new events."""
        now_ist = datetime.now(IST).isoformat(timespec="seconds")
        eff_mode, _ = self._effective_mode()
        if eff_mode == "demo":
            return LiveRefreshResponse(
                status="skipped_demo",
                mode="demo",
                refreshed_at_ist=now_ist,
                message="Demo Replay Mode active; switch to Live Cache to poll live feeds.",
            )

        with self._refresh_lock:
            quotes_resp = self.refresh_live_quotes(force=True)
            quotes_updated = len(quotes_resp.quotes)

            # 1. Refresh last 5 days of daily OHLCV bars into prices.parquet
            new_price_bars = 0
            symbols = {s.ticker: s.yahoo_symbol for s in WATCHLIST}
            symbols[BENCHMARK_TICKER] = BENCHMARK_YAHOO_SYMBOL
            start_dt = (datetime.now(IST) - timedelta(days=6)).strftime("%Y-%m-%d")
            end_dt = (datetime.now(IST) + timedelta(days=1)).strftime("%Y-%m-%d")
            conn = self._get_conn()
            try:
                cache = RawResponseCache(self.settings.raw_cache_path, conn)
                try:
                    bars = YFinanceAdapter(cache=cache).fetch_daily_prices(symbols, start_date=start_dt, end_date=end_dt)
                    if bars:
                        save_prices_parquet(bars, self.settings.parquet_file)
                        new_price_bars = len(bars)
                        self._invalidate_market_caches()
                except Exception:
                    pass

                # 2. Fetch rolling live NSE filings + Indian financial RSS + Google News RSS (all 20 stocks)
                adapters = [
                    NSERssFilingsAdapter(cache=cache),
                    IndianFinancialRssAdapter(cache=cache),
                ]
                if include_google_news:
                    adapters.append(GoogleNewsRssAdapter(cache=cache, request_delay_sec=0.1))

                new_raw_items = 0
                for adapter in adapters:
                    try:
                        items = adapter.fetch_items()
                        ins, _ = upsert_raw_items(conn, items)
                        new_raw_items += ins
                    except Exception:
                        continue
                self._last_news_search_at_ist = datetime.now(IST).isoformat(timespec="seconds")

                # 3. Run batched Gemini extraction on freshest uncached items (if key configured)
                new_extracted = 0
                new_relevant = 0
                if self.settings.gemini_api_key and max_extract > 0:
                    with self._extract_lock:
                        try:
                            client = GeminiResearchClient(settings=self.settings)
                            stats = run_extraction_pipeline(
                                conn,
                                classifier=client,
                                settings=self.settings,
                                limit=max_extract,
                                run_dedup=(new_raw_items > 0),
                                delay_sec=0.5,
                                sample_strategy="recent",
                                batch_size=10,
                            )
                            new_extracted = int(stats.get("extracted", 0))
                            new_relevant = int(stats.get("relevant_events", 0))
                        except Exception:
                            pass

                # 4. Align any unaligned extracted events to NSE calendar
                if new_extracted > 0 or new_price_bars > 0:
                    self._backtest_cache = {}
                prices_df, _, _ = self._load_prices_and_signals()
                self._align_unaligned_events(conn, prices_df)

                total_ev = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM extracted_events WHERE is_relevant_corporate_event = 1"
                    ).fetchone()[0]
                )
                latest_date = None if prices_df.empty else str(prices_df["date"].max())
            finally:
                conn.close()

            trigger_async_backup(self.settings)
            return LiveRefreshResponse(
                status="ok",
                mode=eff_mode,
                refreshed_at_ist=now_ist,
                quotes_updated=quotes_updated,
                new_price_bars=new_price_bars,
                new_raw_items=new_raw_items,
                new_events_extracted=new_extracted,
                new_relevant_events=new_relevant,
                total_extracted_events=total_ev,
                latest_price_date=latest_date,
                message=(
                    f"Searched all 20 stocks: {quotes_updated} quotes, +{new_raw_items} new headlines, "
                    f"+{new_extracted} extracted ({new_relevant} relevant events)."
                ),
            )

    def process_news_backlog_batch(self, batch_size: int = 20) -> dict[str, int]:
        """Process one batch of uncached canonical news items via Gemini and align to NSE sessions."""
        eff_mode, _ = self._effective_mode()
        if eff_mode == "demo" or not self.settings.gemini_api_key:
            return {"pending_selected": 0, "extracted": 0, "relevant_events": 0, "failed": 0}

        if not self._extract_lock.acquire(blocking=False):
            return {"pending_selected": 0, "extracted": 0, "relevant_events": 0, "failed": 0}

        conn = self._get_conn()
        try:
            client = GeminiResearchClient(settings=self.settings)
            stats = run_extraction_pipeline(
                conn,
                classifier=client,
                settings=self.settings,
                limit=batch_size,
                run_dedup=False,
                delay_sec=0.0,
                sample_strategy="recent",
                batch_size=batch_size,
            )
            if stats.get("extracted", 0) > 0:
                self._backtest_cache = {}
                prices_df, _, _ = self._load_prices_and_signals()
                self._align_unaligned_events(conn, prices_df)
            self._last_backlog_batch_at_ist = datetime.now(IST).isoformat(timespec="seconds")
            if stats.get("failed", 0) > 0 and stats.get("extracted", 0) == 0:
                self._last_backlog_error = "Gemini batch temporarily failed or rate-limited; cooling down 60s."
            else:
                self._last_backlog_error = None
            return stats
        except Exception as exc:
            self._last_backlog_error = str(exc)[:180]
            return {"pending_selected": batch_size, "extracted": 0, "relevant_events": 0, "failed": batch_size}
        finally:
            conn.close()
            self._extract_lock.release()

    def get_live_signals(
        self,
        limit: int = 30,
        signal_filter: str | None = None,
    ) -> LiveSignalsResponse:
        """Return deterministic research guidance cards combining live/D0 signals + strictly prior cohorts."""
        prices_df, signals_df, eff_mode = self._load_prices_and_signals()
        events = self._load_extracted_events(eff_mode, prices_df)
        session_label, is_open = get_nse_market_session()
        quotes = self._live_quotes if eff_mode == "live" else {}

        all_items = build_live_signal_guidance(
            events=events,
            prices_df=prices_df,
            signals_df=signals_df,
            live_quotes=quotes,
            min_abn_vol_ratio=self.settings.default_min_abn_vol_ratio,
            min_confidence=self.settings.default_min_confidence,
            limit=max(limit, 50) if signal_filter else limit,
            benchmark_ticker=BENCHMARK_TICKER,
        )

        summary_counts: dict[str, int] = {}
        for item in all_items:
            st = item["signal_status"]
            summary_counts[st] = summary_counts.get(st, 0) + 1

        filtered = (
            [x for x in all_items if x["signal_status"] == signal_filter][:limit]
            if signal_filter
            else all_items[:limit]
        )

        return LiveSignalsResponse(
            mode=eff_mode,
            market_session=session_label,
            is_market_open=is_open,
            generated_at_ist=datetime.now(IST).isoformat(timespec="seconds"),
            summary_counts=summary_counts,
            signals=[LiveSignalGuidanceItem(**x) for x in filtered],
            disclaimer=DISCLOSURES[0],
        )

    def _default_cost_config(self) -> IndianCostConfigSchema:
        return IndianCostConfigSchema(
            stt_rate=self.settings.stt_rate,
            stamp_duty_buy_rate=self.settings.stamp_duty_buy_rate,
            exchange_txn_rate=self.settings.exchange_txn_rate,
            sebi_fee_rate=self.settings.sebi_fee_rate,
            brokerage_rate=self.settings.brokerage_rate,
            gst_rate=self.settings.gst_rate,
            dp_charge_sell_inr=self.settings.dp_charge_sell_inr,
            slippage_bps=self.settings.slippage_bps,
        )

    def _update_open_positions_peaks(self, conn: sqlite3.Connection) -> None:
        """Persist higher live price (or day_high for prior-day positions) into trader_positions.peak_price."""
        if not self._live_quotes:
            return
        now_ist = datetime.now(IST).isoformat(timespec="seconds")
        now_date = now_ist[:10]
        rows = conn.execute(
            "SELECT id, ticker, entry_time_ist, peak_price FROM trader_positions WHERE status = 'OPEN'"
        ).fetchall()
        changed = False
        for row in rows:
            q = self._live_quotes.get(row["ticker"])
            if not q or q.get("live_price") is None:
                continue
            cand_peak = max(float(row["peak_price"]), float(q["live_price"]))
            if str(row["entry_time_ist"])[:10] < now_date and q.get("day_high") is not None:
                cand_peak = max(cand_peak, float(q["day_high"]))
            if cand_peak > float(row["peak_price"]):
                conn.execute(
                    "UPDATE trader_positions SET peak_price = ?, peak_time_ist = ? WHERE id = ?",
                    (cand_peak, now_ist, row["id"]),
                )
                changed = True
        if changed:
            conn.commit()

    def _read_risk_config(self, conn: sqlite3.Connection) -> TraderRiskConfigSchema:
        row = conn.execute("SELECT * FROM trader_risk_config WHERE id = 1").fetchone()
        if row is None:
            now_ist = datetime.now(IST).isoformat(timespec="seconds")
            conn.execute("INSERT OR IGNORE INTO trader_risk_config (id, updated_at) VALUES (1, ?)", (now_ist,))
            conn.commit()
            row = conn.execute("SELECT * FROM trader_risk_config WHERE id = 1").fetchone()
        return TraderRiskConfigSchema(
            capital_inr=float(row["capital_inr"]),
            max_loss_pct=float(row["max_loss_pct"]),
            trailing_activation_pct=float(row["trailing_activation_pct"]),
            trailing_drop_pct=float(row["trailing_drop_pct"]),
            max_position_pct=float(row["max_position_pct"]),
            max_holding_days=int(row["max_holding_days"]),
            exit_on_negative_news=bool(row["exit_on_negative_news"]),
            news_lookback_days=int(row["news_lookback_days"]) if "news_lookback_days" in row.keys() else 3,
            updated_at=str(row["updated_at"]),
        )

    def get_risk_config(self) -> TraderRiskConfigSchema:
        conn = self._get_conn()
        try:
            return self._read_risk_config(conn)
        finally:
            conn.close()

    def update_risk_config(self, req: TraderRiskConfigUpdateRequest) -> TraderRiskConfigSchema:
        now_ist = datetime.now(IST).isoformat(timespec="seconds")
        conn = self._get_conn()
        try:
            conn.execute(
                """
                INSERT INTO trader_risk_config (
                    id, capital_inr, max_loss_pct, trailing_activation_pct, trailing_drop_pct,
                    max_position_pct, max_holding_days, exit_on_negative_news, news_lookback_days, updated_at
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    capital_inr = excluded.capital_inr,
                    max_loss_pct = excluded.max_loss_pct,
                    trailing_activation_pct = excluded.trailing_activation_pct,
                    trailing_drop_pct = excluded.trailing_drop_pct,
                    max_position_pct = excluded.max_position_pct,
                    max_holding_days = excluded.max_holding_days,
                    exit_on_negative_news = excluded.exit_on_negative_news,
                    news_lookback_days = excluded.news_lookback_days,
                    updated_at = excluded.updated_at
                """,
                (
                    req.capital_inr,
                    req.max_loss_pct,
                    req.trailing_activation_pct,
                    req.trailing_drop_pct,
                    req.max_position_pct,
                    req.max_holding_days,
                    1 if req.exit_on_negative_news else 0,
                    req.news_lookback_days,
                    now_ist,
                ),
            )
            if req.apply_to_open:
                conn.execute(
                    """
                    UPDATE trader_positions
                    SET max_loss_pct = ?,
                        trailing_activation_pct = ?,
                        trailing_drop_pct = ?,
                        max_holding_days = ?,
                        exit_on_negative_news = ?
                    WHERE status = 'OPEN'
                    """,
                    (
                        req.max_loss_pct,
                        req.trailing_activation_pct,
                        req.trailing_drop_pct,
                        req.max_holding_days,
                        1 if req.exit_on_negative_news else 0,
                    ),
                )
            conn.commit()
            res_cfg = self._read_risk_config(conn)
        finally:
            conn.close()
        trigger_async_backup(self.settings)
        return res_cfg

    def _current_price_for_ticker(self, ticker: str, prices_df: pd.DataFrame) -> tuple[float | None, float | None]:
        eff_mode, _ = self._effective_mode()
        if eff_mode == "live":
            q = self._live_quotes.get(ticker)
            if q and q.get("live_price") is not None:
                return float(q["live_price"]), (float(q["day_high"]) if q.get("day_high") is not None else None)
        cached_px = self._latest_close_high_by_ticker.get(ticker)
        if cached_px is not None:
            return cached_px
        if not prices_df.empty:
            sub = prices_df[prices_df["ticker"] == ticker]
            if not sub.empty:
                last_row = sub.sort_values("date").iloc[-1]
                return float(last_row["close"]), float(last_row["high"])
        return None, None

    def open_position(self, req: CreatePositionRequest) -> EvaluatedPositionResponse:
        ticker = req.ticker.upper().strip()
        stock = WATCHLIST_BY_TICKER.get(ticker)
        if stock is None:
            raise ValueError(f"Ticker '{ticker}' is not in the 20-stock NSE watchlist.")

        prices_df, _, eff_mode = self._load_prices_and_signals()
        cur_px, day_high = self._current_price_for_ticker(ticker, prices_df)
        entry_px = float(req.entry_price) if req.entry_price is not None else cur_px
        if entry_px is None or entry_px <= 0:
            raise ValueError(f"No live or cached price available for {ticker}; please supply entry_price.")
        eval_px = cur_px if (cur_px is not None and cur_px > 0) else entry_px

        now_ist = datetime.now(IST).isoformat(timespec="seconds")
        peak_px = max(entry_px, eval_px)

        conn = self._get_conn()
        try:
            cfg = self._read_risk_config(conn)
            max_loss = req.max_loss_pct if req.max_loss_pct is not None else cfg.max_loss_pct
            trail_act = req.trailing_activation_pct if req.trailing_activation_pct is not None else cfg.trailing_activation_pct
            trail_drop = req.trailing_drop_pct if req.trailing_drop_pct is not None else cfg.trailing_drop_pct
            max_hold = req.max_holding_days if req.max_holding_days is not None else cfg.max_holding_days
            exit_neg = req.exit_on_negative_news if req.exit_on_negative_news is not None else cfg.exit_on_negative_news

            cur = conn.execute(
                """
                INSERT INTO trader_positions (
                    ticker, company, status, quantity, entry_price, entry_time_ist,
                    peak_price, peak_time_ist, max_loss_pct, trailing_activation_pct,
                    trailing_drop_pct, max_holding_days, exit_on_negative_news, event_id, notes
                ) VALUES (?, ?, 'OPEN', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ticker,
                    stock.company_name,
                    float(req.quantity),
                    entry_px,
                    now_ist,
                    peak_px,
                    now_ist,
                    float(max_loss),
                    float(trail_act),
                    float(trail_drop),
                    int(max_hold),
                    1 if exit_neg else 0,
                    req.event_id,
                    req.notes,
                ),
            )
            conn.commit()
            row = dict(conn.execute("SELECT * FROM trader_positions WHERE id = ?", (cur.lastrowid,)).fetchone())
        finally:
            conn.close()

        if eff_mode == "demo":
            events = self._load_extracted_events(eff_mode, prices_df)
            neg_after = [
                e
                for e in events
                if e["ticker"] == ticker
                and is_severe_negative_event(e)
                and str(e["published_at_ist"]) > str(row["entry_time_ist"])
            ]
        else:
            conn = self._get_conn()
            try:
                neg_rows = conn.execute(
                    """
                    SELECT e.*, r.source_name, r.source_adapter, r.title, r.url, r.timestamp_precision
                    FROM extracted_events e
                    JOIN raw_items r ON r.id = e.raw_item_id
                    WHERE e.is_relevant_corporate_event = 1
                      AND e.direction = 'negative'
                      AND e.ticker = ?
                      AND e.published_at_ist > ?
                    ORDER BY e.published_at_ist DESC, e.id DESC
                    """,
                    (ticker, str(row["entry_time_ist"])),
                ).fetchall()
            finally:
                conn.close()
            neg_after = [e for e in (dict(r) for r in neg_rows) if is_severe_negative_event(e)]
        ev_res = evaluate_position(
            row,
            current_price=eval_px,
            now_ist=now_ist,
            negative_news_after_entry=neg_after,
            cost_cfg=self._default_cost_config(),
            day_high=day_high,
        )
        trigger_async_backup(self.settings)
        return EvaluatedPositionResponse(**ev_res)

    def close_position(self, position_id: int, req: ClosePositionRequest) -> ClosedPositionResponse:
        prices_df, _, _ = self._load_prices_and_signals()
        now_ist = datetime.now(IST).isoformat(timespec="seconds")

        conn = self._get_conn()
        try:
            row = conn.execute("SELECT * FROM trader_positions WHERE id = ?", (position_id,)).fetchone()
            if row is None:
                raise KeyError(f"Position {position_id} not found.")
            pos = dict(row)
            if pos["status"] != "OPEN":
                raise ValueError(f"Position {position_id} is already closed.")

            cur_px, _ = self._current_price_for_ticker(pos["ticker"], prices_df)
            exit_px = float(req.exit_price) if req.exit_price is not None else cur_px
            if exit_px is None or exit_px <= 0:
                raise ValueError("No exit price available; please provide exit_price.")

            qty = float(pos["quantity"])
            entry_px = float(pos["entry_price"])
            peak_px = max(float(pos["peak_price"]), exit_px)

            entry_notional = entry_px * qty
            exit_notional = exit_px * qty
            cost_cfg = self._default_cost_config()
            total_cost = calculate_buy_cost_inr(entry_notional, cost_cfg) + calculate_sell_cost_inr(exit_notional, cost_cfg)
            net_pnl = (exit_notional - entry_notional) - total_cost
            net_ret = (net_pnl / entry_notional) if entry_notional > 0 else 0.0

            conn.execute(
                """
                UPDATE trader_positions
                SET status = 'CLOSED',
                    peak_price = ?,
                    exit_price = ?,
                    exit_time_ist = ?,
                    exit_reason = ?,
                    realized_net_pnl_inr = ?,
                    realized_net_return = ?
                WHERE id = ?
                """,
                (peak_px, exit_px, now_ist, req.exit_reason, net_pnl, net_ret, position_id),
            )
            conn.commit()
            updated = dict(conn.execute("SELECT * FROM trader_positions WHERE id = ?", (position_id,)).fetchone())
        finally:
            conn.close()

        trigger_async_backup(self.settings)
        return ClosedPositionResponse(
            id=int(updated["id"]),
            ticker=str(updated["ticker"]),
            company=str(updated["company"]),
            quantity=float(updated["quantity"]),
            entry_price=float(updated["entry_price"]),
            entry_time_ist=str(updated["entry_time_ist"]),
            peak_price=float(updated["peak_price"]),
            exit_price=float(updated["exit_price"]),
            exit_time_ist=str(updated["exit_time_ist"]),
            exit_reason=str(updated["exit_reason"] or "MANUAL_EXIT"),
            realized_net_pnl_inr=float(updated["realized_net_pnl_inr"] or 0.0),
            realized_net_return=float(updated["realized_net_return"] or 0.0),
        )

    def delete_position(self, position_id: int) -> dict[str, Any]:
        conn = self._get_conn()
        try:
            cur = conn.execute("DELETE FROM trader_positions WHERE id = ?", (position_id,))
            conn.commit()
            if cur.rowcount == 0:
                raise KeyError(f"Position {position_id} not found.")
        finally:
            conn.close()
        trigger_async_backup(self.settings)
        return {"deleted": True, "id": position_id}

    def clear_closed_positions(self) -> dict[str, int]:
        conn = self._get_conn()
        try:
            cur = conn.execute("DELETE FROM trader_positions WHERE status = 'CLOSED'")
            conn.commit()
            cleared = int(cur.rowcount)
        finally:
            conn.close()
        trigger_async_backup(self.settings)
        return {"cleared": cleared}

    def get_trader_desk(self) -> TraderDeskResponse:
        prices_df, _, eff_mode = self._load_prices_and_signals()
        wl = self.get_watchlist()
        now_ist = datetime.now(IST).isoformat(timespec="seconds")
        cost_cfg = self._default_cost_config()

        conn = self._get_conn()
        try:
            risk_cfg = self._read_risk_config(conn)
            open_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM trader_positions WHERE status = 'OPEN' ORDER BY entry_time_ist DESC, id DESC"
                ).fetchall()
            ]
            closed_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM trader_positions WHERE status = 'CLOSED' ORDER BY exit_time_ist DESC, id DESC LIMIT 30"
                ).fetchall()
            ]

            if eff_mode == "demo":
                events = self._load_extracted_events(eff_mode, prices_df)
                idea_events = events
                neg_events = events
            else:
                latest_rows = conn.execute(
                    """
                    SELECT * FROM (
                        SELECT e.*, r.source_name, r.source_adapter, r.title, r.url, r.timestamp_precision,
                               ROW_NUMBER() OVER (PARTITION BY e.ticker ORDER BY e.published_at_ist DESC, e.id DESC) AS rn
                        FROM extracted_events e
                        JOIN raw_items r ON r.id = e.raw_item_id
                        WHERE e.is_relevant_corporate_event = 1
                    )
                    WHERE rn = 1
                    """
                ).fetchall()
                idea_events = self._ensure_aligned_dicts([dict(r) for r in latest_rows], prices_df)
                neg_events = []
                if open_rows:
                    open_ticker_list = sorted({str(p["ticker"]) for p in open_rows})
                    min_entry_time = min(str(p["entry_time_ist"]) for p in open_rows)
                    placeholders = ",".join("?" for _ in open_ticker_list)
                    neg_rows = conn.execute(
                        f"""
                        SELECT e.*, r.source_name, r.source_adapter, r.title, r.url, r.timestamp_precision
                        FROM extracted_events e
                        JOIN raw_items r ON r.id = e.raw_item_id
                        WHERE e.is_relevant_corporate_event = 1
                          AND e.direction = 'negative'
                          AND e.ticker IN ({placeholders})
                          AND e.published_at_ist > ?
                        ORDER BY e.published_at_ist DESC, e.id DESC
                        """,
                        [*open_ticker_list, min_entry_time],
                    ).fetchall()
                    neg_events = [dict(r) for r in neg_rows]

            evaluated_open: list[dict[str, Any]] = []
            any_peak_updated = False
            for pos in open_rows:
                cur_px, day_high = self._current_price_for_ticker(pos["ticker"], prices_df)
                if cur_px is None or cur_px <= 0:
                    cur_px = float(pos["entry_price"])
                neg_after = [
                    e
                    for e in neg_events
                    if e["ticker"] == pos["ticker"]
                    and is_severe_negative_event(e)
                    and str(e["published_at_ist"]) > str(pos["entry_time_ist"])
                ]
                ev_res = evaluate_position(
                    pos,
                    current_price=cur_px,
                    now_ist=now_ist,
                    negative_news_after_entry=neg_after,
                    cost_cfg=cost_cfg,
                    day_high=day_high,
                )
                if ev_res["peak_updated"]:
                    conn.execute(
                        "UPDATE trader_positions SET peak_price = ?, peak_time_ist = ? WHERE id = ?",
                        (ev_res["updated_peak_price"], ev_res["peak_time_ist"], pos["id"]),
                    )
                    any_peak_updated = True
                evaluated_open.append(ev_res)
            if any_peak_updated:
                conn.commit()
        finally:
            conn.close()

        # Sort urgent SELL alerts to the top of open positions
        evaluated_open.sort(
            key=lambda x: (0 if str(x["action"]).startswith("SELL_") else 1, -abs(float(x["net_pnl_inr"])))
        )

        open_tickers = {p["ticker"] for p in evaluated_open}
        wl_dicts = [s.model_dump() for s in wl.stocks]
        trade_ideas = build_trade_ideas(wl_dicts, idea_events, risk_cfg.model_dump(), open_tickers)

        invested_inr = sum(p["entry_price"] * p["quantity"] for p in evaluated_open)
        current_value_inr = sum(p["current_price"] * p["quantity"] for p in evaluated_open)
        unrealized_net_pnl_inr = sum(p["net_pnl_inr"] for p in evaluated_open)
        realized_net_pnl_inr = sum(float(c.get("realized_net_pnl_inr") or 0.0) for c in closed_rows)
        urgent_sell_count = sum(1 for p in evaluated_open if str(p["action"]).startswith("SELL_"))
        profit_lock_armed_count = sum(1 for p in evaluated_open if p["trailing_armed"])

        portfolio_summary = {
            "capital_inr": risk_cfg.capital_inr,
            "open_count": len(evaluated_open),
            "closed_count": len(closed_rows),
            "urgent_sell_count": urgent_sell_count,
            "profit_lock_armed_count": profit_lock_armed_count,
            "invested_inr": round(invested_inr, 2),
            "current_value_inr": round(current_value_inr, 2),
            "unrealized_net_pnl_inr": round(unrealized_net_pnl_inr, 2),
            "realized_net_pnl_inr": round(realized_net_pnl_inr, 2),
            "buy_setups_count": sum(1 for t in trade_ideas if t["setup_status"] == "BUY_SETUP"),
        }

        return TraderDeskResponse(
            mode=eff_mode,
            market_session=wl.market_session,
            is_market_open=wl.is_market_open,
            quotes_updated_at_ist=wl.live_quotes_updated_at_ist,
            risk_config=risk_cfg,
            portfolio_summary=portfolio_summary,
            open_positions=[EvaluatedPositionResponse(**p) for p in evaluated_open],
            closed_positions=[
                ClosedPositionResponse(
                    id=int(c["id"]),
                    ticker=str(c["ticker"]),
                    company=str(c["company"]),
                    quantity=float(c["quantity"]),
                    entry_price=float(c["entry_price"]),
                    entry_time_ist=str(c["entry_time_ist"]),
                    peak_price=float(c["peak_price"]),
                    exit_price=float(c["exit_price"]),
                    exit_time_ist=str(c["exit_time_ist"]),
                    exit_reason=str(c["exit_reason"] or "MANUAL_EXIT"),
                    realized_net_pnl_inr=float(c.get("realized_net_pnl_inr") or 0.0),
                    realized_net_return=float(c.get("realized_net_return") or 0.0),
                )
                for c in closed_rows
            ],
            trade_ideas=[TradeIdeaResponse(**t) for t in trade_ideas],
            disclaimer=(
                "Rule-based trading helper & paper position tracker — NOT automated brokerage execution or registered financial advice. "
                "Final trade execution and risk responsibility rest with you."
            ),
        )
