"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  api,
  type BacktestResult,
  type EventFeedItem,
  type EventStudyResult,
  type ExplanationResponse,
  type RuntimeMode,
  type RuntimeStatus,
  type WatchlistResponse,
} from "@/lib/api";
import { fmtInr, fmtNum, fmtPct, pctColor } from "@/lib/format";
import { CarCurveChart, EquityCurveChart } from "@/components/Charts";

type TabKey = "watchlist" | "events" | "study" | "backtest" | "risk";

export default function Dashboard() {
  const [tab, setTab] = useState<TabKey>("watchlist");
  const [status, setStatus] = useState<RuntimeStatus | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistResponse | null>(null);
  const [events, setEvents] = useState<EventFeedItem[]>([]);
  const [eventsTotal, setEventsTotal] = useState<number>(0);
  const [selectedEvent, setSelectedEvent] = useState<EventFeedItem | null>(null);
  const [study, setStudy] = useState<EventStudyResult | null>(null);
  const [backtest, setBacktest] = useState<BacktestResult | null>(null);
  const [explanation, setExplanation] = useState<ExplanationResponse | null>(null);
  const [explainErr, setExplainErr] = useState<string | null>(null);
  const [loadingExplain, setLoadingExplain] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [filterTicker, setFilterTicker] = useState("");
  const [filterType, setFilterType] = useState("");
  const [filterDir, setFilterDir] = useState("");
  const [minConf, setMinConf] = useState(0);

  // Backtest params
  const [minAbnVol, setMinAbnVol] = useState(1.5);
  const [holdingDays, setHoldingDays] = useState(5);
  const [btMinConf, setBtMinConf] = useState(0.7);
  const [slippageBps, setSlippageBps] = useState(5);
  const [oosSplit, setOosSplit] = useState(0.65);

  const loadCore = useCallback(async () => {
    try {
      setError(null);
      const [st, wl, evs, bt] = await Promise.all([
        api.getStatus(),
        api.getWatchlist(),
        api.getEvents({
          ticker: filterTicker || undefined,
          event_type: filterType || undefined,
          direction: filterDir || undefined,
          min_confidence: minConf,
          limit: 100,
        }),
        api.runBacktest({
          min_abn_vol_ratio: minAbnVol,
          min_confidence: btMinConf,
          holding_days: holdingDays,
          oos_split_ratio: oosSplit,
          costs: {
            stt_rate: 0.001,
            stamp_duty_buy_rate: 0.00015,
            exchange_txn_rate: 0.0000325,
            sebi_fee_rate: 0.000001,
            brokerage_rate: 0.0,
            gst_rate: 0.18,
            dp_charge_sell_inr: 15.34,
            slippage_bps: slippageBps,
          },
        }),
      ]);
      setStatus(st);
      setWatchlist(wl);
      setEvents(evs.events);
      setEventsTotal(evs.total);
      setBacktest(bt);

      if (evs.events.length > 0) {
        const current = evs.events[0];
        setSelectedEvent((prev) => prev ?? current);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to connect to FastAPI backend");
    }
  }, [filterTicker, filterType, filterDir, minConf, minAbnVol, holdingDays, btMinConf, slippageBps, oosSplit]);

  useEffect(() => {
    loadCore();
  }, [loadCore]);

  const inspectEvent = async (ev: EventFeedItem) => {
    setSelectedEvent(ev);
    setExplanation(null);
    setExplainErr(null);
    setTab("study");
    try {
      const res = await api.getEventStudy(ev.id);
      setStudy(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load event study");
    }
  };

  const runCohortStudy = async () => {
    try {
      setSelectedEvent(null);
      setExplanation(null);
      setExplainErr(null);
      const res = await api.getCohortStudy({
        ticker: filterTicker || undefined,
        event_type: filterType || undefined,
        direction: filterDir || undefined,
      });
      setStudy(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Cohort study failed");
    }
  };

  const handleExplain = async () => {
    if (!selectedEvent) return;
    setLoadingExplain(true);
    setExplainErr(null);
    try {
      const resp = await api.explainEvent(selectedEvent.id);
      setExplanation(resp);
    } catch (e) {
      setExplainErr(e instanceof Error ? e.message : "Explanation request failed");
    } finally {
      setLoadingExplain(false);
    }
  };

  const toggleMode = async (mode: RuntimeMode) => {
    await api.setMode(mode);
    setSelectedEvent(null);
    setStudy(null);
    setExplanation(null);
    await loadCore();
  };

  const runBacktestSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await loadCore();
  };

  return (
    <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
      {/* Header */}
      <header className="mb-5 flex flex-col gap-4 border-b border-slate-800 pb-5 md:flex-row md:items-center md:justify-between">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold tracking-tight text-white">MarketMind AI</h1>
            <span className="rounded-full border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
              NSE Event-Driven Quant Research
            </span>
            {status?.is_demo && (
              <span className="rounded-full border border-amber-500/50 bg-amber-500/15 px-2.5 py-0.5 text-xs font-semibold text-amber-300">
                DEMO MODE (CACHED REAL DATA)
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Gemini interprets text only ({status?.gemini_model ?? "configured"}). All returns, abnormal volume, event studies, and backtests are computed deterministically in Python.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {watchlist?.benchmark?.close && (
            <div className="rounded-lg border border-slate-800 bg-slate-900/80 px-3 py-1.5 text-xs">
              <span className="text-slate-400">NIFTY 50: </span>
              <span className="font-semibold text-white">{fmtNum(watchlist.benchmark.close, 1)}</span>{" "}
              <span className={pctColor(watchlist.benchmark.ret_1d)}>
                ({fmtPct(watchlist.benchmark.ret_1d)})
              </span>
            </div>
          )}
          <div className="inline-flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs">
            <button
              onClick={() => toggleMode("live")}
              className={`rounded-md px-3 py-1 font-medium transition ${
                status?.mode === "live" ? "bg-emerald-600 text-white" : "text-slate-400 hover:text-white"
              }`}
            >
              Live Cache
            </button>
            <button
              onClick={() => toggleMode("demo")}
              className={`rounded-md px-3 py-1 font-medium transition ${
                status?.mode === "demo" ? "bg-amber-600 text-white" : "text-slate-400 hover:text-white"
              }`}
            >
              Demo Replay
            </button>
          </div>
        </div>
      </header>

      {/* Banners */}
      {status?.demo_banner && (
        <div className="mb-4 rounded-lg border border-amber-500/40 bg-amber-950/30 px-4 py-2.5 text-xs text-amber-200">
          {status.demo_banner}
        </div>
      )}
      {error && (
        <div className="mb-4 rounded-lg border border-rose-500/40 bg-rose-950/30 px-4 py-2.5 text-xs text-rose-200">
          API Error: {error}
        </div>
      )}

      {/* Status Summary Strip */}
      {status && (
        <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Daily OHLCV Bars</div>
            <div className="mt-1 text-lg font-semibold text-white">{status.counts.price_bars.toLocaleString()}</div>
            <div className="text-[11px] text-slate-500">Latest: {status.latest_price_date ?? "—"}</div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Ingested Filings & News</div>
            <div className="mt-1 text-lg font-semibold text-white">{status.counts.raw_items.toLocaleString()}</div>
            <div className="text-[11px] text-slate-500">Canonical: {status.counts.canonical_items.toLocaleString()}</div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Extracted Events</div>
            <div className="mt-1 text-lg font-semibold text-white">{status.counts.extracted_events.toLocaleString()}</div>
            <div className="text-[11px] text-slate-500">
              Gemini Key: {status.gemini_configured ? "Configured" : "Not Set"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">OOS Backtest Net</div>
            <div className={`mt-1 text-lg font-semibold ${pctColor(backtest?.out_of_sample?.total_return_net)}`}>
              {fmtPct(backtest?.out_of_sample?.total_return_net)}
            </div>
            <div className="text-[11px] text-slate-500">
              Trades: {backtest?.out_of_sample?.n_trades ?? 0} (Split: {backtest?.split_date ?? "—"})
            </div>
          </div>
        </div>
      )}

      {/* Navigation Tabs */}
      <nav className="mb-5 flex flex-wrap gap-2 border-b border-slate-800 pb-3 text-sm">
        {(
          [
            ["watchlist", "1. Watchlist (20 NSE)"],
            ["events", `2. Event Feed (${eventsTotal})`],
            ["study", "3. Event Study & Explanation"],
            ["backtest", "4. Strategy Backtest & OOS"],
            ["risk", "5. Risk Profile & Data Limits"],
          ] as [TabKey, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              tab === key
                ? "bg-slate-800 text-white border border-slate-700"
                : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
            }`}
          >
            {label}
          </button>
        ))}
      </nav>

      {/* TAB 1: WATCHLIST */}
      {tab === "watchlist" && watchlist && (
        <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/50">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/70 text-[11px] uppercase text-slate-400">
              <tr>
                <th className="px-3 py-3">Ticker</th>
                <th className="px-3 py-3">Sector</th>
                <th className="px-3 py-3 text-right">Close (INR)</th>
                <th className="px-3 py-3 text-right">1D %</th>
                <th className="px-3 py-3 text-right">5D Mom</th>
                <th className="px-3 py-3 text-right">20D Mom</th>
                <th className="px-3 py-3 text-right">Rel vs Nifty</th>
                <th className="px-3 py-3 text-right">20D Vol (Ann)</th>
                <th className="px-3 py-3 text-right">Abn Vol</th>
                <th className="px-3 py-3 text-right">Events</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {watchlist.stocks.map((s) => (
                <tr
                  key={s.ticker}
                  onClick={() => {
                    setFilterTicker(s.ticker);
                    setTab("events");
                  }}
                  className="cursor-pointer hover:bg-slate-800/50 transition"
                >
                  <td className="px-3 py-2.5 font-semibold text-white">
                    {s.ticker}
                    <div className="text-[11px] font-normal text-slate-400">{s.company_name}</div>
                  </td>
                  <td className="px-3 py-2.5 text-slate-300">{s.sector}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-white">{fmtNum(s.close, 2)}</td>
                  <td className={`px-3 py-2.5 text-right font-mono ${pctColor(s.ret_1d)}`}>{fmtPct(s.ret_1d)}</td>
                  <td className={`px-3 py-2.5 text-right font-mono ${pctColor(s.mom_5d)}`}>{fmtPct(s.mom_5d)}</td>
                  <td className={`px-3 py-2.5 text-right font-mono ${pctColor(s.mom_20d)}`}>{fmtPct(s.mom_20d)}</td>
                  <td className={`px-3 py-2.5 text-right font-mono ${pctColor(s.rel_mom_20d)}`}>{fmtPct(s.rel_mom_20d)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-slate-300">{fmtPct(s.vol_20d)}</td>
                  <td className="px-3 py-2.5 text-right font-mono">
                    <span
                      className={`rounded px-1.5 py-0.5 ${
                        (s.abn_vol_ratio ?? 0) >= 1.5
                          ? "bg-amber-500/20 text-amber-300 font-semibold"
                          : "text-slate-300"
                      }`}
                    >
                      {s.abn_vol_ratio !== null ? `${s.abn_vol_ratio.toFixed(2)}x` : "—"}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono text-slate-300">{s.recent_event_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* TAB 2: EVENT FEED */}
      {tab === "events" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-xs">
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Ticker</label>
              <select
                value={filterTicker}
                onChange={(e) => setFilterTicker(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
              >
                <option value="">All 20 Tickers</option>
                {watchlist?.stocks.map((s) => (
                  <option key={s.ticker} value={s.ticker}>
                    {s.ticker}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Event Type</label>
              <select
                value={filterType}
                onChange={(e) => setFilterType(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
              >
                <option value="">All Types</option>
                <option value="earnings">earnings</option>
                <option value="regulation">regulation</option>
                <option value="m_and_a">m_and_a</option>
                <option value="leadership">leadership</option>
                <option value="sector">sector</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Direction</label>
              <select
                value={filterDir}
                onChange={(e) => setFilterDir(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
              >
                <option value="">All</option>
                <option value="positive">positive</option>
                <option value="negative">negative</option>
                <option value="neutral">neutral</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Min Confidence ({minConf.toFixed(2)})</label>
              <input
                type="range"
                min="0"
                max="0.95"
                step="0.05"
                value={minConf}
                onChange={(e) => setMinConf(Number(e.target.value))}
                className="w-32"
              />
            </div>
            <button
              onClick={() => {
                runCohortStudy();
                setTab("study");
              }}
              className="ml-auto rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500"
            >
              Run Cohort Event Study
            </button>
          </div>

          {events.length === 0 ? (
            <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-8 text-center text-sm text-slate-400">
              No extracted corporate events yet for the current filter. Run{" "}
              <code className="rounded bg-slate-800 px-1.5 py-0.5 text-emerald-300">
                scripts/extract_events.py
              </code>{" "}
              with your <code className="rounded bg-slate-800 px-1.5 py-0.5">GEMINI_API_KEY</code> in{" "}
              <code className="rounded bg-slate-800 px-1.5 py-0.5">.env</code> to populate structured events from the{" "}
              {status?.counts.canonical_items.toLocaleString() ?? 0} deduplicated real news & filing items.
            </div>
          ) : (
            <div className="space-y-2">
              {events.map((ev) => (
                <div
                  key={ev.id}
                  onClick={() => inspectEvent(ev)}
                  className="cursor-pointer rounded-xl border border-slate-800 bg-slate-900/50 p-3.5 hover:border-emerald-500/50 transition"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-xs font-bold text-white">
                        {ev.ticker}
                      </span>
                      <span className="rounded bg-indigo-500/15 px-2 py-0.5 text-[11px] text-indigo-300">
                        {ev.event_type}
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                          ev.direction === "positive"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : ev.direction === "negative"
                              ? "bg-rose-500/15 text-rose-300"
                              : "bg-slate-700/50 text-slate-300"
                        }`}
                      >
                        {ev.direction} (conf {ev.confidence.toFixed(2)})
                      </span>
                      <span className="text-[11px] text-slate-400">
                        {ev.source_name} • {ev.published_at_ist.slice(0, 16)} IST
                      </span>
                    </div>
                    <div className="flex items-center gap-3 text-xs font-mono">
                      <span className="text-slate-400">
                        D0: <span className="text-slate-200">{ev.event_trading_date ?? "—"}</span>
                      </span>
                      <span className={pctColor(ev.ret_1d_d0)}>D0 Ret: {fmtPct(ev.ret_1d_d0)}</span>
                      <span className={(ev.abn_vol_ratio_d0 ?? 0) >= 1.5 ? "text-amber-300 font-semibold" : "text-slate-300"}>
                        AbnVol: {ev.abn_vol_ratio_d0 !== null ? `${ev.abn_vol_ratio_d0.toFixed(2)}x` : "—"}
                      </span>
                    </div>
                  </div>
                  <p className="mt-2 text-sm text-slate-100">{ev.title}</p>
                  <div className="mt-1 flex items-center justify-between text-xs text-slate-400">
                    <span>{ev.key_catalyst}</span>
                    {ev.source_link && (
                      <a
                        href={ev.source_link}
                        target="_blank"
                        rel="noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="text-sky-400 hover:underline ml-3 shrink-0"
                      >
                        Source Link ↗
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 3: EVENT STUDY & GROUNDED EXPLANATION */}
      {tab === "study" && (
        <div className="space-y-5">
          {!study ? (
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-center text-sm text-slate-400">
              Select an event from the Event Feed or click{" "}
              <button onClick={runCohortStudy} className="text-emerald-400 underline">
                Run Cohort Study
              </button>{" "}
              to compute market-model abnormal returns and CAR significance tests.
            </div>
          ) : (
            <>
              <div className="grid gap-4 lg:grid-cols-3">
                <div className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-base font-semibold text-white">
                        Market-Model CAR Curve: {study.cohort_label}
                      </h2>
                      <p className="text-xs text-slate-400">
                        Estimation Window [{study.estimation_window[0]}, {study.estimation_window[1]}] • Valid Cohort Events:{" "}
                        <span className="text-white font-semibold">{study.n_valid}</span> / {study.n_requested}
                      </p>
                    </div>
                    {study.single_event_beta !== null && (
                      <div className="text-xs font-mono text-slate-300">
                        α={study.single_event_alpha?.toFixed(4)} • β={study.single_event_beta?.toFixed(2)} • D0 AbnVol=
                        {study.single_event_abn_vol_d0 !== null ? `${study.single_event_abn_vol_d0.toFixed(2)}x` : "—"}
                      </div>
                    )}
                  </div>
                  <CarCurveChart curve={study.curve} />
                  {study.warnings.map((w, idx) => (
                    <div key={idx} className="rounded border border-amber-500/40 bg-amber-950/30 px-3 py-1.5 text-xs text-amber-200">
                      {w}
                    </div>
                  ))}
                </div>

                {/* Grounded Gemini Plain-Language Explanation */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 flex flex-col justify-between space-y-3">
                  <div>
                    <div className="flex items-center justify-between">
                      <h3 className="text-sm font-semibold text-white">Grounded Research Explanation</h3>
                      <span className="text-[11px] text-slate-400">{status?.gemini_model}</span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-400">
                      Gemini receives strictly the pre-computed Python metrics JSON and cites exact numbers.
                    </p>
                    {selectedEvent ? (
                      <button
                        onClick={handleExplain}
                        disabled={loadingExplain}
                        className="mt-3 w-full rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        {loadingExplain ? "Generating Grounded Explanation..." : `Explain ${selectedEvent.ticker} Event`}
                      </button>
                    ) : (
                      <div className="mt-3 rounded border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400">
                        Click a specific event in the Event Feed to generate an event-level Gemini explanation.
                      </div>
                    )}

                    {explainErr && (
                      <div className="mt-3 rounded border border-rose-500/40 bg-rose-950/30 p-2.5 text-xs text-rose-200">
                        {explainErr}
                      </div>
                    )}

                    {explanation && (
                      <div className="mt-3 space-y-2.5 text-xs">
                        <p className="font-medium text-slate-100">{explanation.explanation.headline_summary}</p>
                        <ul className="list-disc pl-4 space-y-1 text-slate-300">
                          {explanation.explanation.evidence_bullets.map((b, i) => (
                            <li key={i}>{b}</li>
                          ))}
                        </ul>
                        <div className="rounded border border-slate-800 bg-slate-950/70 p-2 text-[11px] text-amber-200">
                          {explanation.explanation.caveats_and_risks.join(" ")}
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {explanation.explanation.cited_metrics.map((m, i) => (
                            <span key={i} className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                              {m}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                  <div className="border-t border-slate-800 pt-2 text-[11px] text-slate-500">
                    Research tool only — not investment advice.
                  </div>
                </div>
              </div>

              {/* CAR Horizon Significance Table */}
              <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/50">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 bg-slate-950/70 text-[11px] uppercase text-slate-400">
                    <tr>
                      <th className="px-3 py-2.5">Horizon</th>
                      <th className="px-3 py-2.5 text-right">N</th>
                      {selectedEvent && <th className="px-3 py-2.5 text-right">This Event CAR</th>}
                      <th className="px-3 py-2.5 text-right">Cohort Mean CAR</th>
                      <th className="px-3 py-2.5 text-right">Median CAR</th>
                      <th className="px-3 py-2.5 text-right">Win Rate</th>
                      <th className="px-3 py-2.5 text-right">t-stat</th>
                      <th className="px-3 py-2.5 text-right">p-value</th>
                      <th className="px-3 py-2.5 text-right">Wilcoxon p</th>
                      <th className="px-3 py-2.5">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 font-mono">
                    {study.horizons.map((h) => (
                      <tr key={h.horizon}>
                        <td className="px-3 py-2 text-white">{h.horizon}</td>
                        <td className="px-3 py-2 text-right">{h.n_events}</td>
                        {selectedEvent && (
                          <td className={`px-3 py-2 text-right ${pctColor(study.single_event_horizons[h.horizon])}`}>
                            {fmtPct(study.single_event_horizons[h.horizon])}
                          </td>
                        )}
                        <td className={`px-3 py-2 text-right ${pctColor(h.mean_car)}`}>{fmtPct(h.mean_car)}</td>
                        <td className={`px-3 py-2 text-right ${pctColor(h.median_car)}`}>{fmtPct(h.median_car)}</td>
                        <td className="px-3 py-2 text-right">{fmtPct(h.win_rate, 1)}</td>
                        <td className="px-3 py-2 text-right">{fmtNum(h.t_stat, 2)}</td>
                        <td className="px-3 py-2 text-right">{fmtNum(h.p_value, 4)}</td>
                        <td className="px-3 py-2 text-right">{fmtNum(h.wilcoxon_p_value, 4)}</td>
                        <td className="px-3 py-2 font-sans">
                          {h.status === "insufficient_sample" ? (
                            <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-300">
                              Insufficient Sample (&lt;5)
                            </span>
                          ) : h.is_significant_5pct ? (
                            <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-300">
                              Significant (p&lt;0.05)
                            </span>
                          ) : (
                            <span className="text-[11px] text-slate-400">Not significant</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Similar Prior Events */}
              {study.similar_past_events.length > 0 && (
                <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
                  <h3 className="mb-2 text-sm font-semibold text-white">
                    Similar Past Events (Strictly Prior to Target Timestamp)
                  </h3>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-800 text-[11px] uppercase text-slate-400">
                        <tr>
                          <th className="py-2 pr-3">Date</th>
                          <th className="py-2 pr-3">Ticker</th>
                          <th className="py-2 pr-3">Catalyst</th>
                          <th className="py-2 pr-3 text-right">D0 AbnVol</th>
                          <th className="py-2 pr-3 text-right">CAR [0,+1]</th>
                          <th className="py-2 text-right">CAR [0,+5]</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/60">
                        {study.similar_past_events.map((se, i) => (
                          <tr key={i}>
                            <td className="py-2 pr-3 font-mono text-slate-400">{se.event_trading_date ?? se.published_at_ist.slice(0, 10)}</td>
                            <td className="py-2 pr-3 font-semibold text-white">{se.ticker}</td>
                            <td className="py-2 pr-3 text-slate-300">{se.key_catalyst}</td>
                            <td className="py-2 pr-3 text-right font-mono">{se.abn_vol_ratio_d0 ? `${se.abn_vol_ratio_d0.toFixed(2)}x` : "—"}</td>
                            <td className={`py-2 pr-3 text-right font-mono ${pctColor(se.car_0_1)}`}>{fmtPct(se.car_0_1)}</td>
                            <td className={`py-2 text-right font-mono ${pctColor(se.car_0_5)}`}>{fmtPct(se.car_0_5)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* TAB 4: STRATEGY BACKTEST & OOS SPLIT */}
      {tab === "backtest" && (
        <div className="space-y-5">
          <form
            onSubmit={runBacktestSubmit}
            className="grid grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4 text-xs sm:grid-cols-6"
          >
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Min AbnVol (x)</label>
              <input
                type="number"
                step="0.1"
                value={minAbnVol}
                onChange={(e) => setMinAbnVol(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Holding Days (H)</label>
              <input
                type="number"
                min="1"
                max="30"
                value={holdingDays}
                onChange={(e) => setHoldingDays(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Min Confidence</label>
              <input
                type="number"
                step="0.05"
                min="0"
                max="1"
                value={btMinConf}
                onChange={(e) => setBtMinConf(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Slippage (bps)</label>
              <input
                type="number"
                step="1"
                min="0"
                value={slippageBps}
                onChange={(e) => setSlippageBps(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">OOS Split Ratio</label>
              <input
                type="number"
                step="0.05"
                min="0.3"
                max="0.9"
                value={oosSplit}
                onChange={(e) => setOosSplit(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
              />
            </div>
            <div className="flex items-end">
              <button type="submit" className="w-full rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500">
                Re-Run Backtest
              </button>
            </div>
          </form>

          {backtest && (
            <>
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between text-xs text-slate-400">
                  <span>
                    Long-only fixed-horizon ({backtest.params.holding_days}d), entered strictly at{" "}
                    <code className="text-slate-200">Open[D0+1]</code> after D0 abnormal volume confirmation.
                  </span>
                  <span>Includes STT (0.1% B/S), Stamp (0.015% B), NSE/SEBI, 18% GST, DP ₹15.34, Slippage.</span>
                </div>
                <EquityCurveChart curve={backtest.equity_curve} splitDate={backtest.split_date} />
                {backtest.warnings.map((w, idx) => (
                  <div key={idx} className="rounded border border-amber-500/40 bg-amber-950/30 px-3 py-1.5 text-xs text-amber-200">
                    {w}
                  </div>
                ))}
              </div>

              <div className="grid gap-4 md:grid-cols-3">
                {[backtest.full_period, backtest.in_sample, backtest.out_of_sample].map((pm) => (
                  <div key={pm.label} className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 text-xs space-y-2">
                    <div className="flex items-center justify-between">
                      <h3 className="text-sm font-semibold text-white">{pm.label}</h3>
                      <span className="text-[11px] text-slate-400">
                        {pm.start_date ?? "—"} → {pm.end_date ?? "—"}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-y-1.5 font-mono">
                      <span className="text-slate-400 font-sans">Trades</span>
                      <span className="text-right text-white">{pm.n_trades}</span>
                      <span className="text-slate-400 font-sans">Net Return</span>
                      <span className={`text-right ${pctColor(pm.total_return_net)}`}>{fmtPct(pm.total_return_net)}</span>
                      <span className="text-slate-400 font-sans">Nifty 50 Return</span>
                      <span className={`text-right ${pctColor(pm.benchmark_return)}`}>{fmtPct(pm.benchmark_return)}</span>
                      <span className="text-slate-400 font-sans">Excess Return</span>
                      <span className={`text-right ${pctColor(pm.excess_return_net)}`}>{fmtPct(pm.excess_return_net)}</span>
                      <span className="text-slate-400 font-sans">Max Drawdown</span>
                      <span className="text-right text-rose-400">{fmtPct(pm.max_drawdown)}</span>
                      <span className="text-slate-400 font-sans">Sharpe Ratio</span>
                      <span className="text-right text-white">{fmtNum(pm.sharpe_ratio, 2)}</span>
                      <span className="text-slate-400 font-sans">Win Rate</span>
                      <span className="text-right text-white">{fmtPct(pm.win_rate, 1)}</span>
                      <span className="text-slate-400 font-sans">Indian Txn Costs</span>
                      <span className="text-right text-slate-300">{fmtInr(pm.total_costs_inr)}</span>
                    </div>
                  </div>
                ))}
              </div>

              {backtest.trades.length > 0 && (
                <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/50">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-800 bg-slate-950/70 text-[11px] uppercase text-slate-400">
                      <tr>
                        <th className="px-3 py-2.5">Ticker</th>
                        <th className="px-3 py-2.5">Split</th>
                        <th className="px-3 py-2.5">D0</th>
                        <th className="px-3 py-2.5">Entry (Open)</th>
                        <th className="px-3 py-2.5">Exit (Close)</th>
                        <th className="px-3 py-2.5 text-right">AbnVol</th>
                        <th className="px-3 py-2.5 text-right">Gross</th>
                        <th className="px-3 py-2.5 text-right">Costs (INR)</th>
                        <th className="px-3 py-2.5 text-right">Net Ret</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70 font-mono">
                      {backtest.trades.map((tr, i) => (
                        <tr key={i}>
                          <td className="px-3 py-2 font-semibold text-white">{tr.ticker}</td>
                          <td className="px-3 py-2 font-sans text-[11px] text-slate-300">{tr.split}</td>
                          <td className="px-3 py-2 text-slate-400">{tr.event_trading_date}</td>
                          <td className="px-3 py-2">{tr.entry_date} @ {fmtNum(tr.entry_price, 1)}</td>
                          <td className="px-3 py-2">{tr.exit_date} @ {fmtNum(tr.exit_price, 1)}</td>
                          <td className="px-3 py-2 text-right">{tr.abn_vol_ratio_d0.toFixed(2)}x</td>
                          <td className={`px-3 py-2 text-right ${pctColor(tr.gross_return)}`}>{fmtPct(tr.gross_return)}</td>
                          <td className="px-3 py-2 text-right text-slate-400">{fmtInr(tr.total_cost_inr)}</td>
                          <td className={`px-3 py-2 text-right ${pctColor(tr.net_return)}`}>{fmtPct(tr.net_return)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* TAB 5: RISK PROFILE & DATA SOURCE LIMITS */}
      {tab === "risk" && status && (
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3">
            <h2 className="text-base font-semibold text-white">Methodological Disclosures & Risk Profile</h2>
            <ul className="list-disc pl-5 space-y-2 text-xs text-slate-300">
              {status.disclosures.map((d, i) => (
                <li key={i}>{d}</li>
              ))}
            </ul>
            {backtest && (
              <div className="mt-3 grid grid-cols-2 gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs font-mono">
                <span className="font-sans text-slate-400">Strategy Max Drawdown</span>
                <span className="text-right text-rose-400">{fmtPct(backtest.full_period.max_drawdown)}</span>
                <span className="font-sans text-slate-400">Nifty 50 Max Drawdown</span>
                <span className="text-right text-rose-300">{fmtPct(backtest.full_period.benchmark_max_drawdown)}</span>
                <span className="font-sans text-slate-400">Total Friction Paid</span>
                <span className="text-right text-slate-200">{fmtInr(backtest.full_period.total_costs_inr)}</span>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3">
            <h2 className="text-base font-semibold text-white">Swappable Data Sources & Limits</h2>
            <div className="space-y-3">
              {status.data_sources.map((src) => (
                <div key={src.adapter_name} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-white">{src.adapter_name}</span>
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] uppercase text-emerald-300">
                      {src.domain} • {src.status}
                    </span>
                  </div>
                  <ul className="mt-2 list-disc pl-4 space-y-1 text-slate-400">
                    {src.limits.map((lim, idx) => (
                      <li key={idx}>{lim}</li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
