"""Service layer bridging SQLite/Parquet storage, demo snapshot replay, quant engine, and Gemini."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from app.adapters.demo_replay import DemoReplayMarketAdapter, DemoReplayNewsAdapter
from app.adapters.financial_rss import IndianFinancialRssAdapter
from app.adapters.google_news_rss import GoogleNewsRssAdapter
from app.adapters.nse_rss import NSERssFilingsAdapter
from app.adapters.yahoo_prices import YFinanceAdapter
from app.api.schemas import (
    EventFeedItemResponse,
    EventsListResponse,
    ExplanationResponse,
    RuntimeStatusResponse,
    WatchlistResponse,
    WatchlistRowResponse,
)
from app.config import Settings, get_settings
from app.db import get_connection, init_db, load_prices_parquet
from app.extraction.gemini_client import GeminiResearchClient
from app.quant.backtest import StrategyCandidateEvent, run_backtest
from app.quant.calendar import NSETradingCalendar, align_event_to_trading_day
from app.quant.event_study import EventStudyInputEvent, run_event_study
from app.quant.signals import compute_daily_signals
from app.schemas.events import GroundedExplanationLLM
from app.schemas.quant import BacktestRequestSchema, BacktestResultSchema, EventStudyResultSchema
from app.watchlist import BENCHMARK_TICKER, WATCHLIST, WATCHLIST_BY_TICKER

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
        self._signals_cache_key: tuple[str, int] | None = None
        self._signals_cache_df: pd.DataFrame | None = None

    def set_mode(self, mode: Literal["live", "demo"]) -> Literal["live", "demo"]:
        self.mode = mode
        self._signals_cache_key = None
        self._signals_cache_df = None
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
        prices_df = load_prices_parquet(pq_path)
        cache_key = (str(pq_path), len(prices_df))
        if self._signals_cache_key == cache_key and self._signals_cache_df is not None:
            return prices_df, self._signals_cache_df, eff_mode
        signals_df = compute_daily_signals(prices_df, benchmark_ticker=BENCHMARK_TICKER)
        self._signals_cache_key = cache_key
        self._signals_cache_df = signals_df
        return prices_df, signals_df, eff_mode

    def _get_conn(self) -> sqlite3.Connection:
        init_db(self.settings)
        return get_connection(self.settings.db_file)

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
            can_cnt = conn.execute("SELECT COUNT(*) FROM raw_items WHERE is_canonical = 1").fetchone()[0]
            ev_cnt = conn.execute("SELECT COUNT(*) FROM extracted_events WHERE is_relevant_corporate_event = 1").fetchone()[0]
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
            },
            latest_price_date=latest_date,
            data_sources=sources,
            disclosures=DISCLOSURES,
        )

    def get_watchlist(self) -> WatchlistResponse:
        prices_df, signals_df, eff_mode = self._load_prices_and_signals()
        events = self._load_extracted_events(eff_mode, prices_df)
        event_counts: dict[str, int] = {}
        for ev in events:
            t = ev["ticker"]
            event_counts[t] = event_counts.get(t, 0) + 1

        latest_by_ticker: dict[str, dict[str, Any]] = {}
        if not signals_df.empty:
            latest_rows = signals_df.sort_values("date").groupby("ticker", as_index=False).last()
            for _, r in latest_rows.iterrows():
                latest_by_ticker[str(r["ticker"])] = r.to_dict()

        def _clean(v: Any) -> float | None:
            if v is None or pd.isna(v):
                return None
            return float(v)

        bench_row = latest_by_ticker.get(BENCHMARK_TICKER, {})
        benchmark = {
            "ticker": BENCHMARK_TICKER,
            "latest_date": bench_row.get("date"),
            "close": _clean(bench_row.get("close")),
            "ret_1d": _clean(bench_row.get("ret_1d")),
            "mom_20d": _clean(bench_row.get("mom_20d")),
            "vol_20d": _clean(bench_row.get("vol_20d")),
        }

        stocks: list[WatchlistRowResponse] = []
        for s in WATCHLIST:
            row = latest_by_ticker.get(s.ticker, {})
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
                )
            )
        return WatchlistResponse(mode=eff_mode, benchmark=benchmark, stocks=stocks)

    def list_events(
        self,
        ticker: str | None = None,
        event_type: str | None = None,
        direction: str | None = None,
        min_confidence: float = 0.0,
        limit: int = 50,
        offset: int = 0,
    ) -> EventsListResponse:
        prices_df, signals_df, eff_mode = self._load_prices_and_signals()
        events = self._load_extracted_events(eff_mode, prices_df)

        sig_map: dict[tuple[str, str], tuple[float | None, float | None]] = {}
        if not signals_df.empty:
            for _, r in signals_df.iterrows():
                r1 = None if pd.isna(r.get("ret_1d")) else float(r["ret_1d"])
                av = None if pd.isna(r.get("abn_vol_ratio")) else float(r["abn_vol_ratio"])
                sig_map[(str(r["ticker"]), str(r["date"]))] = (r1, av)

        filtered = []
        for ev in events:
            if ticker and ev["ticker"] != ticker.upper():
                continue
            if event_type and ev["event_type"] != event_type:
                continue
            if direction and ev["direction"] != direction:
                continue
            if float(ev.get("confidence", 0.0)) < min_confidence:
                continue
            d0 = ev.get("event_trading_date")
            r1, av = sig_map.get((ev["ticker"], d0), (None, None)) if d0 else (None, None)
            filtered.append(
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
        total = len(filtered)
        return EventsListResponse(mode=eff_mode, total=total, events=filtered[offset : offset + limit])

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
        return run_backtest(
            candidates,
            prices_df=prices_df,
            signals_df=signals_df,
            params=req,
            benchmark_ticker=BENCHMARK_TICKER,
        )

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
