"use client";

import React, { useEffect, useState } from "react";
import {
  api,
  type EvaluatedPosition,
  type TradeIdea,
  type TraderDeskResponse,
} from "@/lib/api";
import { fmtInr, fmtNum, fmtPct, pctColor } from "@/lib/format";

interface TradeDeskProps {
  desk: TraderDeskResponse | null;
  onChanged: () => Promise<void>;
  onInspectEventId?: (eventId: number) => void;
}

const ACTION_BADGE: Record<string, { cls: string }> = {
  SELL_STOP_LOSS: { cls: "border-rose-500 bg-rose-600/25 text-rose-200 animate-pulse" },
  SELL_PROFIT_LOCK: { cls: "border-amber-400 bg-amber-500/25 text-amber-200 animate-pulse" },
  SELL_NEGATIVE_NEWS: { cls: "border-rose-500/60 bg-rose-500/15 text-rose-300" },
  SELL_TIME_EXIT: { cls: "border-amber-500/60 bg-amber-500/15 text-amber-300" },
  HOLD_TRAILING_ARMED: { cls: "border-emerald-500/60 bg-emerald-500/15 text-emerald-300" },
  HOLD_NEAR_STOP: { cls: "border-amber-500/50 bg-amber-500/10 text-amber-300" },
  HOLD: { cls: "border-slate-700 bg-slate-800 text-slate-200" },
};

const SETUP_BADGE: Record<string, { label: string; cls: string }> = {
  BUY_SETUP: { label: "BUY SETUP", cls: "border-emerald-500/50 bg-emerald-500/15 text-emerald-300" },
  WATCH_SETUP: { label: "WATCH", cls: "border-sky-500/40 bg-sky-500/15 text-sky-300" },
  AVOID_NEGATIVE_NEWS: { label: "AVOID (NEG NEWS)", cls: "border-rose-500/50 bg-rose-500/15 text-rose-300" },
  NEUTRAL: { label: "NEUTRAL", cls: "border-slate-700 bg-slate-800 text-slate-400" },
};

function computeWhatIf(pos: EvaluatedPosition, simPrice: number, simPeak: number) {
  const peak = Math.max(simPeak, simPrice);
  const peakGainPct = ((peak / pos.entry_price) - 1) * 100;
  const dropFromPeakPct = peak > 0 ? ((peak - simPrice) / peak) * 100 : 0;
  const stopLossPx = pos.entry_price * (1 - pos.max_loss_pct / 100);
  const trailingArmed = peakGainPct >= pos.trailing_activation_pct;
  const trailingStopPx = trailingArmed ? peak * (1 - pos.trailing_drop_pct / 100) : null;
  const grossPct = ((simPrice / pos.entry_price) - 1) * 100;

  let advice = "HOLD — Within Risk Limits";
  let badgeCls = "border-slate-700 bg-slate-800 text-slate-200";
  if (simPrice <= stopLossPx) {
    advice = "SELL NOW — Max Loss Limit Hit";
    badgeCls = "border-rose-500 bg-rose-600/25 text-rose-200";
  } else if (trailingArmed && trailingStopPx !== null && simPrice <= trailingStopPx) {
    advice = "SELL NOW — Lock Profit (Dropped from Peak)";
    badgeCls = "border-amber-400 bg-amber-500/25 text-amber-200";
  } else if (trailingArmed) {
    advice = "HOLD — Trailing Profit-Lock Armed";
    badgeCls = "border-emerald-500/60 bg-emerald-500/15 text-emerald-300";
  }
  return { peak, peakGainPct, dropFromPeakPct, stopLossPx, trailingArmed, trailingStopPx, grossPct, advice, badgeCls };
}

export default function TradeDesk({ desk, onChanged, onInspectEventId }: TradeDeskProps) {
  // Risk rules state
  const [capitalInr, setCapitalInr] = useState(100000);
  const [maxLossPct, setMaxLossPct] = useState(3.0);
  const [trailActPct, setTrailActPct] = useState(2.0);
  const [trailDropPct, setTrailDropPct] = useState(1.5);
  const [maxPosPct, setMaxPosPct] = useState(20.0);
  const [maxHoldDays, setMaxHoldDays] = useState(10);
  const [exitOnNegNews, setExitOnNegNews] = useState(true);
  const [newsLookbackDays, setNewsLookbackDays] = useState(3);
  const [applyToOpen, setApplyToOpen] = useState(true);
  const [savingRisk, setSavingRisk] = useState(false);

  // Quick Buy / Log position form state
  const [buyTicker, setBuyTicker] = useState("SUNPHARMA");
  const [buyQty, setBuyQty] = useState(10);
  const [buyPrice, setBuyPrice] = useState<string>("");
  const [buyNotes, setBuyNotes] = useState("");
  const [submittingBuy, setSubmittingBuy] = useState(false);

  // UI filters & what-if simulator
  const [ideaFilter, setIdeaFilter] = useState<string>("");
  const [busyPosId, setBusyPosId] = useState<number | null>(null);
  const [refreshingPnl, setRefreshingPnl] = useState(false);
  const [resettingPnl, setResettingPnl] = useState(false);
  const [whatIfState, setWhatIfState] = useState<Record<number, { price: number; peak: number }>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!desk) return;
    setCapitalInr(desk.risk_config.capital_inr);
    setMaxLossPct(desk.risk_config.max_loss_pct);
    setTrailActPct(desk.risk_config.trailing_activation_pct);
    setTrailDropPct(desk.risk_config.trailing_drop_pct);
    setMaxPosPct(desk.risk_config.max_position_pct);
    setMaxHoldDays(desk.risk_config.max_holding_days);
    setExitOnNegNews(desk.risk_config.exit_on_negative_news);
    setNewsLookbackDays(desk.risk_config.news_lookback_days ?? 3);
  }, [desk]);

  // Keep default suggested qty synced when user switches buyTicker
  useEffect(() => {
    if (!desk) return;
    const idea = desk.trade_ideas.find((i) => i.ticker === buyTicker);
    if (idea) {
      setBuyQty(idea.suggested_qty);
    }
  }, [buyTicker, desk]);

  if (!desk) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-8 text-center text-sm text-slate-400">
        Loading Live Trade Desk...
      </div>
    );
  }

  const urgentPositions = desk.open_positions.filter((p) => p.action.startsWith("SELL_"));

  const handleSaveRisk = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingRisk(true);
    setErr(null);
    setMsg(null);
    try {
      await api.updateRiskConfig({
        capital_inr: capitalInr,
        max_loss_pct: maxLossPct,
        trailing_activation_pct: trailActPct,
        trailing_drop_pct: trailDropPct,
        max_position_pct: maxPosPct,
        max_holding_days: maxHoldDays,
        exit_on_negative_news: exitOnNegNews,
        news_lookback_days: newsLookbackDays,
        apply_to_open: applyToOpen,
      });
      setMsg("Risk rules saved and applied.");
      await onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save risk config");
    } finally {
      setSavingRisk(false);
    }
  };

  const handleOpenManual = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmittingBuy(true);
    setErr(null);
    setMsg(null);
    try {
      const parsedPx = buyPrice.trim() ? Number(buyPrice) : undefined;
      const created = await api.openPosition({
        ticker: buyTicker,
        quantity: buyQty,
        entry_price: parsedPx,
        notes: buyNotes,
      });
      setBuyPrice("");
      setBuyNotes("");
      setMsg(`Opened ${created.ticker} (${created.quantity} shares @ ₹${fmtNum(created.entry_price, 2)}).`);
      await onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to open position");
    } finally {
      setSubmittingBuy(false);
    }
  };

  const handleQuickBuyIdea = async (idea: TradeIdea) => {
    setSubmittingBuy(true);
    setErr(null);
    setMsg(null);
    try {
      const created = await api.openPosition({
        ticker: idea.ticker,
        quantity: idea.suggested_qty,
        entry_price: idea.live_price,
        event_id: idea.latest_event_id,
        notes: `${idea.setup_status} | ${idea.entry_timing.slice(0, 80)}`,
      });
      setMsg(`Tracking ${created.ticker} (${created.quantity} shares @ ₹${fmtNum(created.entry_price, 2)}).`);
      await onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to track trade idea");
    } finally {
      setSubmittingBuy(false);
    }
  };

  const handleSellNow = async (pos: EvaluatedPosition) => {
    setBusyPosId(pos.id);
    setErr(null);
    setMsg(null);
    try {
      const closed = await api.closePosition(pos.id, {
        exit_price: pos.current_price,
        exit_reason: pos.action.startsWith("SELL_") ? pos.action : "MANUAL_EXIT",
      });
      setMsg(
        `Sold ${closed.ticker} @ ₹${fmtNum(closed.exit_price, 2)} | Realized Net P&L: ${fmtInr(closed.realized_net_pnl_inr)} (${fmtPct(closed.realized_net_return)})`,
      );
      await onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to close position");
    } finally {
      setBusyPosId(null);
    }
  };

  const handleDelete = async (posId: number) => {
    setBusyPosId(posId);
    setErr(null);
    try {
      await api.deletePosition(posId);
      await onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to remove position");
    } finally {
      setBusyPosId(null);
    }
  };

  const handleRefreshPnl = async () => {
    setRefreshingPnl(true);
    setErr(null);
    setMsg(null);
    try {
      const q = await api.getLiveQuotes(true);
      await onChanged();
      const ts = q.updated_at_ist ? q.updated_at_ist.slice(11, 19) + " IST" : "latest snapshot";
      setMsg(`Live P&L refreshed (${ts}, ${Object.keys(q.quotes).length} quotes updated).`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to refresh live P&L");
    } finally {
      setRefreshingPnl(false);
    }
  };

  const handleResetRealizedPnl = async () => {
    if (
      typeof window !== "undefined" &&
      !window.confirm("Clear closed trade history and reset Realized Net P&L to ₹0? Open positions will not be affected.")
    ) {
      return;
    }
    setResettingPnl(true);
    setErr(null);
    setMsg(null);
    try {
      const res = await api.clearClosedPositions();
      setMsg(`Cleared ${res.cleared} closed trade(s). Realized Net P&L reset to ₹0.`);
      await onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to reset realized P&L");
    } finally {
      setResettingPnl(false);
    }
  };

  const selectedIdea = desk.trade_ideas.find((i) => i.ticker === buyTicker);

  return (
    <div className="space-y-5">
      {/* Feedback Banners */}
      {msg && (
        <div className="flex items-center justify-between rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-4 py-2 text-xs text-emerald-200">
          <span>{msg}</span>
          <button onClick={() => setMsg(null)} className="ml-4 text-emerald-400 hover:text-white">
            ✕
          </button>
        </div>
      )}
      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-4 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      {/* URGENT EXIT ALERTS STRIP */}
      {urgentPositions.length > 0 && (
        <div className="space-y-2 rounded-xl border border-rose-500/60 bg-rose-950/30 p-4">
          <div className="text-xs font-bold uppercase tracking-wider text-rose-300">
            Urgent Exit Alerts ({urgentPositions.length}) — Action Recommended
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {urgentPositions.map((pos) => (
              <div
                key={pos.id}
                className="flex flex-col justify-between gap-2 rounded-lg border border-rose-500/40 bg-slate-950/80 p-3 text-xs"
              >
                <div>
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-sm font-bold text-white">{pos.ticker}</span>
                    <span className="rounded bg-rose-600/30 px-2 py-0.5 font-semibold text-rose-200">
                      {pos.headline_advice}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-300">{pos.reason}</p>
                </div>
                <div className="flex items-center justify-between border-t border-slate-800 pt-2">
                  <span className={`font-mono font-semibold ${pos.net_pnl_inr >= 0 ? "text-emerald-300" : "text-rose-300"}`}>
                    Est. Net P&L: {fmtInr(pos.net_pnl_inr)} ({pos.net_return_pct >= 0 ? "+" : ""}
                    {pos.net_return_pct.toFixed(2)}%)
                  </span>
                  <button
                    onClick={() => handleSellNow(pos)}
                    disabled={busyPosId === pos.id}
                    className="rounded-md bg-rose-600 px-3 py-1 font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
                  >
                    Mark Sold @ ₹{fmtNum(pos.current_price, 1)}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* PORTFOLIO KPI STRIP */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
          <div className="text-[11px] uppercase text-slate-400">Open Positions</div>
          <div className="mt-1 font-mono text-lg font-bold text-white">{desk.portfolio_summary.open_count}</div>
          <div className="text-[11px] text-slate-400">
            Profit-Lock Armed: {desk.portfolio_summary.profit_lock_armed_count}
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
          <div className="text-[11px] uppercase text-slate-400">Invested / Current</div>
          <div className="mt-1 font-mono text-sm font-semibold text-white">
            {fmtInr(desk.portfolio_summary.invested_inr)}
          </div>
          <div className="font-mono text-[11px] text-slate-400">
            Now: {fmtInr(desk.portfolio_summary.current_value_inr)}
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between gap-2">
              <div className="text-[11px] uppercase text-slate-400">Unrealized Net P&amp;L</div>
              <button
                onClick={handleRefreshPnl}
                disabled={refreshingPnl || desk.mode === "demo"}
                className="rounded border border-sky-500/40 bg-sky-500/15 px-2 py-0.5 text-[10px] font-semibold text-sky-300 hover:bg-sky-500/25 disabled:opacity-40"
              >
                {refreshingPnl ? "Refreshing..." : "Refresh P&L"}
              </button>
            </div>
            <div
              className={`mt-1 font-mono text-lg font-bold ${
                desk.portfolio_summary.unrealized_net_pnl_inr >= 0 ? "text-emerald-400" : "text-rose-400"
              }`}
            >
              {fmtInr(desk.portfolio_summary.unrealized_net_pnl_inr)}
            </div>
          </div>
          <div className="text-[11px] text-slate-500">After Indian STT/GST/DP</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between gap-2">
              <div className="text-[11px] uppercase text-slate-400">Realized Net P&amp;L</div>
              {desk.portfolio_summary.closed_count > 0 && (
                <button
                  onClick={handleResetRealizedPnl}
                  disabled={resettingPnl}
                  className="rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] font-medium text-slate-300 hover:border-rose-500 hover:text-rose-300 disabled:opacity-40"
                >
                  {resettingPnl ? "Clearing..." : "Reset P&L"}
                </button>
              )}
            </div>
            <div
              className={`mt-1 font-mono text-lg font-bold ${
                desk.portfolio_summary.realized_net_pnl_inr >= 0 ? "text-emerald-400" : "text-rose-400"
              }`}
            >
              {fmtInr(desk.portfolio_summary.realized_net_pnl_inr)}
            </div>
          </div>
          <div className="text-[11px] text-slate-500">Closed Trades: {desk.portfolio_summary.closed_count}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
          <div className="text-[11px] uppercase text-slate-400">Buy Setups / Exit Alerts</div>
          <div className="mt-1 font-mono text-lg font-bold text-emerald-300">
            {desk.portfolio_summary.buy_setups_count}{" "}
            <span className="text-slate-500">/</span>{" "}
            <span className={desk.portfolio_summary.urgent_sell_count > 0 ? "text-rose-400" : "text-slate-400"}>
              {desk.portfolio_summary.urgent_sell_count}
            </span>
          </div>
          <div className="text-[11px] text-slate-500">Capital: {fmtInr(desk.risk_config.capital_inr)}</div>
        </div>
      </div>

      {/* RISK MANAGEMENT RULES + BUY/LOG POSITION FORM */}
      <div className="grid gap-4 lg:grid-cols-3">
        {/* Risk Config Form */}
        <form
          onSubmit={handleSaveRisk}
          className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-white">Your Risk Management Rules</h2>
              <p className="text-[11px] text-slate-400">
                Set your max bearable loss (%) and how much pullback from the stock&apos;s peak triggers a profit-lock sell alert.
              </p>
            </div>
            <button
              type="submit"
              disabled={savingRisk}
              className="rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {savingRisk ? "Saving..." : "Save Risk Rules"}
            </button>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Trading Capital (₹)</label>
              <input
                type="number"
                min="1000"
                step="5000"
                value={capitalInr}
                onChange={(e) => setCapitalInr(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-rose-300 mb-1">Max Bearable Loss (%)</label>
              <input
                type="number"
                min="0.5"
                max="50"
                step="0.25"
                value={maxLossPct}
                onChange={(e) => setMaxLossPct(Number(e.target.value))}
                className="w-full rounded border border-rose-500/40 bg-slate-950 px-2.5 py-1.5 font-mono text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-emerald-300 mb-1">Profit-Lock Arms At (+%)</label>
              <input
                type="number"
                min="0"
                max="50"
                step="0.25"
                value={trailActPct}
                onChange={(e) => setTrailActPct(Number(e.target.value))}
                className="w-full rounded border border-emerald-500/40 bg-slate-950 px-2.5 py-1.5 font-mono text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-amber-300 mb-1">Sell If Drops From Peak (-%)</label>
              <input
                type="number"
                min="0.25"
                max="30"
                step="0.25"
                value={trailDropPct}
                onChange={(e) => setTrailDropPct(Number(e.target.value))}
                className="w-full rounded border border-amber-500/40 bg-slate-950 px-2.5 py-1.5 font-mono text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Max Position Size (%)</label>
              <input
                type="number"
                min="5"
                max="100"
                step="5"
                value={maxPosPct}
                onChange={(e) => setMaxPosPct(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Max Hold (Days)</label>
              <input
                type="number"
                min="1"
                max="90"
                value={maxHoldDays}
                onChange={(e) => setMaxHoldDays(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-sky-300 mb-1">News Window (Days)</label>
              <input
                type="number"
                min="1"
                max="30"
                value={newsLookbackDays}
                onChange={(e) => setNewsLookbackDays(Number(e.target.value))}
                className="w-full rounded border border-sky-500/40 bg-slate-950 px-2.5 py-1.5 font-mono text-white"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-5 pt-1 text-[11px] text-slate-300">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={exitOnNegNews}
                onChange={(e) => setExitOnNegNews(e.target.checked)}
                className="rounded border-slate-700 bg-slate-950"
              />
              Advise exit if breaking negative news arrives after entry
            </label>
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={applyToOpen}
                onChange={(e) => setApplyToOpen(e.target.checked)}
                className="rounded border-slate-700 bg-slate-950"
              />
              Apply updated rules to existing open positions
            </label>
          </div>
        </form>

        {/* Quick Log / Buy Position Form */}
        <form
          onSubmit={handleOpenManual}
          className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3 text-xs"
        >
          <div>
            <h2 className="text-sm font-semibold text-white">Track a Buy / Open Position</h2>
            <p className="text-[11px] text-slate-400">
              Log a stock you bought (or paper trade) so MarketMind tracks its peak &amp; tells you when to pull out.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">NSE Ticker</label>
              <select
                value={buyTicker}
                onChange={(e) => setBuyTicker(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
              >
                {desk.trade_ideas.map((i) => (
                  <option key={i.ticker} value={i.ticker}>
                    {i.ticker} (₹{fmtNum(i.live_price, 1)})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Quantity (Shares)</label>
              <input
                type="number"
                min="1"
                step="1"
                value={buyQty}
                onChange={(e) => setBuyQty(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">
                Entry ₹ (blank = Live ₹{selectedIdea ? fmtNum(selectedIdea.live_price, 1) : "—"})
              </label>
              <input
                type="number"
                step="0.05"
                placeholder={selectedIdea ? String(selectedIdea.live_price.toFixed(2)) : "Live price"}
                value={buyPrice}
                onChange={(e) => setBuyPrice(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Notes (optional)</label>
              <input
                type="text"
                placeholder="e.g. Q3 breakout"
                value={buyNotes}
                onChange={(e) => setBuyNotes(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
              />
            </div>
          </div>
          <button
            type="submit"
            disabled={submittingBuy}
            className="w-full rounded-lg bg-sky-600 px-3 py-2 font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {submittingBuy ? "Logging Position..." : `Buy / Track ${buyTicker}`}
          </button>
        </form>
      </div>

      {/* ACTIVE POSITIONS ("WHEN TO PULL OUT") */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-white">
            Active Positions &amp; Live Exit Advisor ({desk.open_positions.length})
          </h2>
          <div className="flex items-center gap-3">
            <span className="text-[11px] text-slate-400">
              Tracks Peak Price automatically • Includes Indian STT/GST/DP charges
            </span>
            <button
              onClick={handleRefreshPnl}
              disabled={refreshingPnl || desk.mode === "demo"}
              className="rounded-lg border border-sky-500/40 bg-sky-600/20 px-3 py-1 text-xs font-semibold text-sky-200 hover:bg-sky-600/35 disabled:opacity-40"
            >
              {refreshingPnl ? "Refreshing P&L..." : "Refresh Live P&L"}
            </button>
          </div>
        </div>

        {desk.open_positions.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-6 text-center text-xs text-slate-400">
            No open positions yet. Click <strong className="text-white">&quot;Track / Buy @ Live ₹&quot;</strong> on any Trade Idea below or log a position above to monitor stop-loss &amp; peak-reached profit locks.
          </div>
        ) : (
          <div className="space-y-3">
            {desk.open_positions.map((pos) => {
              const badge = ACTION_BADGE[pos.action] ?? ACTION_BADGE.HOLD;
              const wi = whatIfState[pos.id];
              const wiEval = wi ? computeWhatIf(pos, wi.price, wi.peak) : null;

              // Visual progress between stop-loss (0%) and peak/target (100%)
              const rangeTop = Math.max(pos.peak_price, pos.trailing_activation_price, pos.current_price) * 1.01;
              const rangeLow = pos.stop_loss_price * 0.99;
              const span = Math.max(rangeTop - rangeLow, 0.01);
              const pctPos = Math.min(100, Math.max(0, ((pos.current_price - rangeLow) / span) * 100));
              const pctStop = Math.min(100, Math.max(0, ((pos.stop_loss_price - rangeLow) / span) * 100));
              const pctTrail = pos.trailing_stop_price
                ? Math.min(100, Math.max(0, ((pos.trailing_stop_price - rangeLow) / span) * 100))
                : null;

              return (
                <div
                  key={pos.id}
                  className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <span className="rounded bg-slate-800 px-2.5 py-0.5 font-mono text-sm font-bold text-white">
                        {pos.ticker}
                      </span>
                      <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${badge.cls}`}>
                        {pos.headline_advice}
                      </span>
                      <span className="text-slate-400">
                        {pos.quantity} sh • Held {pos.days_held}d/{pos.max_holding_days}d
                      </span>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        onClick={() =>
                          setWhatIfState((prev) => {
                            if (prev[pos.id]) {
                              const copy = { ...prev };
                              delete copy[pos.id];
                              return copy;
                            }
                            return { ...prev, [pos.id]: { price: pos.current_price, peak: pos.peak_price } };
                          })
                        }
                        className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-300 hover:border-sky-500 hover:text-white"
                      >
                        {wi ? "Close What-If" : "Test What-If Price"}
                      </button>
                      <button
                        onClick={() => handleSellNow(pos)}
                        disabled={busyPosId === pos.id}
                        className="rounded bg-emerald-600 px-2.5 py-1 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        Mark Sold @ ₹{fmtNum(pos.current_price, 1)}
                      </button>
                      <button
                        onClick={() => handleDelete(pos.id)}
                        disabled={busyPosId === pos.id}
                        className="rounded border border-slate-700 px-2 py-1 text-slate-400 hover:border-rose-500 hover:text-rose-300"
                      >
                        Remove
                      </button>
                    </div>
                  </div>

                  {/* Metrics Grid */}
                  <div className="grid grid-cols-2 gap-3 rounded-lg border border-slate-800/80 bg-slate-950/60 p-3 font-mono sm:grid-cols-6">
                    <div>
                      <div className="font-sans text-[10px] uppercase text-slate-400">Entry</div>
                      <div className="text-white">₹{fmtNum(pos.entry_price, 2)}</div>
                    </div>
                    <div>
                      <div className="font-sans text-[10px] uppercase text-slate-400">Live Price</div>
                      <div className="text-white font-semibold">₹{fmtNum(pos.current_price, 2)}</div>
                    </div>
                    <div>
                      <div className="font-sans text-[10px] uppercase text-emerald-300">Max Reached (Peak)</div>
                      <div className="text-emerald-300">
                        ₹{fmtNum(pos.peak_price, 2)} ({pos.peak_gain_pct >= 0 ? "+" : ""}
                        {pos.peak_gain_pct.toFixed(2)}%)
                      </div>
                      <div className="font-sans text-[10px] text-slate-400">
                        Pullback: -{pos.drop_from_peak_pct.toFixed(2)}%
                      </div>
                    </div>
                    <div>
                      <div className="font-sans text-[10px] uppercase text-rose-300">Hard Stop (-{pos.max_loss_pct}%)</div>
                      <div className="text-rose-300">₹{fmtNum(pos.stop_loss_price, 2)}</div>
                      <div className="font-sans text-[10px] text-slate-400">
                        {pos.distance_to_stop_loss_pct.toFixed(2)}% buffer
                      </div>
                    </div>
                    <div>
                      <div className="font-sans text-[10px] uppercase text-amber-300">
                        Profit-Lock (-{pos.trailing_drop_pct}%)
                      </div>
                      {pos.trailing_armed && pos.trailing_stop_price ? (
                        <>
                          <div className="text-amber-300">₹{fmtNum(pos.trailing_stop_price, 2)}</div>
                          <div className="font-sans text-[10px] text-emerald-400">ARMED</div>
                        </>
                      ) : (
                        <>
                          <div className="text-slate-400">Arms @ ₹{fmtNum(pos.trailing_activation_price, 2)}</div>
                          <div className="font-sans text-[10px] text-slate-500">+{pos.trailing_activation_pct}% needed</div>
                        </>
                      )}
                    </div>
                    <div>
                      <div className="font-sans text-[10px] uppercase text-slate-400">Est. Net P&amp;L</div>
                      <div className={`font-semibold ${pos.net_pnl_inr >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                        {fmtInr(pos.net_pnl_inr)}
                      </div>
                      <div className={`text-[10px] ${pos.net_return_pct >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                        {pos.net_return_pct >= 0 ? "+" : ""}
                        {pos.net_return_pct.toFixed(2)}% net
                      </div>
                    </div>
                  </div>

                  {/* Visual Stop -> Live -> Peak Bar */}
                  <div className="relative h-2 w-full rounded-full bg-slate-800">
                    <div
                      title={`Hard Stop ₹${pos.stop_loss_price.toFixed(2)}`}
                      style={{ left: `${pctStop}%` }}
                      className="absolute -top-0.5 h-3 w-1 rounded bg-rose-500"
                    />
                    {pctTrail !== null && (
                      <div
                        title={`Profit-Lock Stop ₹${pos.trailing_stop_price?.toFixed(2)}`}
                        style={{ left: `${pctTrail}%` }}
                        className="absolute -top-0.5 h-3 w-1 rounded bg-amber-400"
                      />
                    )}
                    <div
                      title={`Current ₹${pos.current_price.toFixed(2)}`}
                      style={{ left: `${pctPos}%` }}
                      className="absolute -top-1 h-4 w-2 -translate-x-1/2 rounded-sm bg-sky-400 shadow"
                    />
                  </div>

                  <p className="text-slate-300">{pos.reason}</p>

                  {/* Interactive What-If Price Simulator */}
                  {wi && wiEval && (
                    <div className="rounded-lg border border-sky-500/40 bg-sky-950/20 p-3 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-sky-300">
                          What-If Simulator (Does not modify your saved position)
                        </span>
                        <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${wiEval.badgeCls}`}>
                          {wiEval.advice}
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-4">
                        <label className="flex-1 min-w-[220px]">
                          <div className="flex justify-between text-[11px] text-slate-300 mb-1">
                            <span>Simulated Price: ₹{fmtNum(wi.price, 2)} ({wiEval.grossPct >= 0 ? "+" : ""}{wiEval.grossPct.toFixed(2)}%)</span>
                            <span>Sim Peak: ₹{fmtNum(wiEval.peak, 2)} (+{wiEval.peakGainPct.toFixed(2)}%)</span>
                          </div>
                          <input
                            type="range"
                            min={(pos.entry_price * 0.88).toFixed(2)}
                            max={(pos.entry_price * 1.15).toFixed(2)}
                            step="0.5"
                            value={wi.price}
                            onChange={(e) => {
                              const nextPx = Number(e.target.value);
                              setWhatIfState((prev) => ({
                                ...prev,
                                [pos.id]: {
                                  price: nextPx,
                                  peak: Math.max(prev[pos.id]?.peak ?? pos.peak_price, nextPx),
                                },
                              }));
                            }}
                            className="w-full"
                          />
                        </label>
                        <button
                          onClick={() =>
                            setWhatIfState((prev) => ({
                              ...prev,
                              [pos.id]: { price: pos.current_price, peak: pos.peak_price },
                            }))
                          }
                          className="rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white"
                        >
                          Reset Peak
                        </button>
                      </div>
                      <div className="text-[11px] text-slate-400 font-mono">
                        Hard Stop: ₹{fmtNum(wiEval.stopLossPx, 2)} •{" "}
                        {wiEval.trailingArmed && wiEval.trailingStopPx
                          ? `Profit-Lock Armed @ ₹${fmtNum(wiEval.trailingStopPx, 2)} (Drop from Sim Peak: -${wiEval.dropFromPeakPct.toFixed(2)}%)`
                          : `Profit-Lock arms at +${pos.trailing_activation_pct}% (₹${fmtNum(pos.trailing_activation_price, 2)})`}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* LIVE TRADE IDEAS ("WHAT & WHEN TO ENTER") */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-white">Live Trade Ideas (What &amp; When to Enter)</h2>
            <p className="text-[11px] text-slate-400">
              Ranks all 20 NSE watchlist stocks using live price, volume confirmation, momentum vs Nifty 50, and latest Gemini news.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5 text-xs">
            {[
              ["", "All (20)"],
              ["BUY_SETUP", "Buy Setups"],
              ["WATCH_SETUP", "Watch"],
              ["AVOID_NEGATIVE_NEWS", "Avoid (Neg News)"],
            ].map(([val, lbl]) => (
              <button
                key={val}
                onClick={() => setIdeaFilter(val)}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  ideaFilter === val
                    ? "bg-slate-800 text-white border border-slate-700"
                    : "text-slate-400 hover:bg-slate-900 hover:text-white"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>

        <div className="grid gap-3 md:grid-cols-2">
          {desk.trade_ideas
            .filter((i) => !ideaFilter || i.setup_status === ideaFilter)
            .map((idea) => {
              const badge = SETUP_BADGE[idea.setup_status] ?? SETUP_BADGE.NEUTRAL;
              return (
                <div
                  key={idea.ticker}
                  className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2.5 text-xs"
                >
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-xs font-bold text-white">
                          {idea.ticker}
                        </span>
                        <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                          {badge.label}
                        </span>
                        {idea.already_held && (
                          <span className="rounded bg-sky-500/20 px-2 py-0.5 text-[10px] font-semibold text-sky-300">
                            HELD
                          </span>
                        )}
                      </div>
                      <div className="font-mono text-xs">
                        <span className="font-semibold text-white">₹{fmtNum(idea.live_price, 1)}</span>{" "}
                        <span className={pctColor(idea.day_change_pct)}>({fmtPct(idea.day_change_pct)})</span>
                      </div>
                    </div>

                    <p className="text-slate-200">{idea.why}</p>
                    <div className="text-[11px] text-slate-400">
                      <span className="text-slate-300 font-medium">Timing:</span> {idea.entry_timing}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2">
                    <div className="font-mono text-[11px] text-slate-300">
                      Qty {idea.suggested_qty} • Stop ₹{fmtNum(idea.stop_loss_price, 1)} • Lock Arms ₹
                      {fmtNum(idea.trailing_activation_price, 1)} • Risk {fmtInr(idea.max_risk_inr)}
                    </div>
                    <div className="flex items-center gap-2">
                      {idea.latest_event_id && onInspectEventId && (
                        <button
                          onClick={() => onInspectEventId(idea.latest_event_id!)}
                          className="text-[11px] text-sky-400 hover:underline"
                        >
                          CAR Study
                        </button>
                      )}
                      <button
                        onClick={() => handleQuickBuyIdea(idea)}
                        disabled={submittingBuy}
                        className="rounded-md bg-emerald-600/90 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        Track / Buy @ ₹{fmtNum(idea.live_price, 1)}
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
        </div>
      </div>

      {/* CLOSED TRADE HISTORY */}
      {desk.closed_positions.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Closed Trade History</h3>
            <button
              onClick={handleResetRealizedPnl}
              disabled={resettingPnl}
              className="rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:border-rose-500 hover:text-rose-300 disabled:opacity-40"
            >
              {resettingPnl ? "Clearing..." : "Reset Realized P&L"}
            </button>
          </div>
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-[11px] uppercase text-slate-400">
              <tr>
                <th className="py-2 pr-3">Ticker</th>
                <th className="py-2 pr-3 text-right">Qty</th>
                <th className="py-2 pr-3 text-right">Entry ₹</th>
                <th className="py-2 pr-3 text-right">Peak ₹</th>
                <th className="py-2 pr-3 text-right">Exit ₹</th>
                <th className="py-2 pr-3">Reason</th>
                <th className="py-2 text-right">Realized Net P&amp;L</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 font-mono">
              {desk.closed_positions.map((c) => (
                <tr key={c.id}>
                  <td className="py-2 pr-3 font-semibold text-white">{c.ticker}</td>
                  <td className="py-2 pr-3 text-right">{c.quantity}</td>
                  <td className="py-2 pr-3 text-right">₹{fmtNum(c.entry_price, 2)}</td>
                  <td className="py-2 pr-3 text-right text-emerald-300">₹{fmtNum(c.peak_price, 2)}</td>
                  <td className="py-2 pr-3 text-right">₹{fmtNum(c.exit_price, 2)}</td>
                  <td className="py-2 pr-3 font-sans text-slate-300">{c.exit_reason}</td>
                  <td className={`py-2 text-right ${c.realized_net_pnl_inr >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                    {fmtInr(c.realized_net_pnl_inr)} ({fmtPct(c.realized_net_return)})
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-4 py-2.5 text-[11px] text-slate-400">
        {desk.disclaimer}
      </div>
    </div>
  );
}
