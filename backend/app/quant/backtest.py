"""Long-only event + abnormal-volume backtester with Indian costs and chronological OOS split."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
import pandas as pd

from app.quant.calendar import NSETradingCalendar
from app.quant.costs import calculate_buy_cost_inr, calculate_sell_cost_inr
from app.schemas.quant import (
    BacktestRequestSchema,
    BacktestResultSchema,
    EquityPointSchema,
    PeriodMetricsSchema,
    TradeRecordSchema,
)


@dataclass(frozen=True)
class StrategyCandidateEvent:
    event_id: int | None
    ticker: str
    event_type: str
    direction: str
    confidence: float
    published_at_ist: str
    event_trading_date: str | None


def _max_drawdown(equity: pd.Series) -> float | None:
    if equity.empty:
        return None
    peak = equity.cummax()
    dd = (equity / peak) - 1.0
    return float(dd.min())


def _sharpe_ratio(daily_returns: pd.Series, risk_free_annual: float = 0.065) -> float | None:
    clean = daily_returns.dropna()
    if len(clean) < 10:
        return None
    rf_daily = (1.0 + risk_free_annual) ** (1.0 / 252.0) - 1.0
    excess = clean - rf_daily
    std = float(excess.std(ddof=1))
    if std <= 1e-12:
        return None
    return float((excess.mean() / std) * np.sqrt(252.0))


def _summarize_period(
    label: str,
    curve_df: pd.DataFrame,
    trades: list[TradeRecordSchema],
    risk_free_annual: float,
) -> PeriodMetricsSchema:
    if curve_df.empty:
        return PeriodMetricsSchema(
            label=label,
            start_date=None,
            end_date=None,
            n_trades=0,
            total_return_gross=None,
            total_return_net=None,
            annualized_return_net=None,
            sharpe_ratio=None,
            max_drawdown=None,
            win_rate=None,
            avg_trade_return_net=None,
            total_costs_inr=0.0,
            benchmark_return=None,
            benchmark_max_drawdown=None,
            excess_return_net=None,
            status="insufficient_sample",
        )

    start_eq = float(curve_df["strategy_equity"].iloc[0])
    end_eq = float(curve_df["strategy_equity"].iloc[-1])
    total_ret_net = (end_eq / start_eq) - 1.0 if start_eq > 0 else None

    start_bench = float(curve_df["benchmark_equity"].iloc[0])
    end_bench = float(curve_df["benchmark_equity"].iloc[-1])
    bench_ret = (end_bench / start_bench) - 1.0 if start_bench > 0 else None

    n_days = max(len(curve_df) - 1, 1)
    ann_ret_net = (
        float((1.0 + total_ret_net) ** (252.0 / n_days) - 1.0)
        if total_ret_net is not None and total_ret_net > -1.0
        else None
    )

    strat_rets = curve_df["strategy_equity"].pct_change(1)
    sharpe = _sharpe_ratio(strat_rets, risk_free_annual=risk_free_annual)
    mdd = _max_drawdown(curve_df["strategy_equity"])
    bench_mdd = _max_drawdown(curve_df["benchmark_equity"])

    n_trades = len(trades)
    if n_trades > 0:
        total_costs = float(sum(t.total_cost_inr for t in trades))
        gross_pnl = sum((t.exit_price - t.entry_price) * t.shares for t in trades)
        total_ret_gross = float(gross_pnl / start_eq) if start_eq > 0 else None
        win_rate = float(np.mean([t.net_return > 0 for t in trades]))
        avg_trade_net = float(np.mean([t.net_return for t in trades]))
    else:
        total_costs = 0.0
        total_ret_gross = 0.0
        win_rate = None
        avg_trade_net = None

    excess = (
        float(total_ret_net - bench_ret)
        if total_ret_net is not None and bench_ret is not None
        else None
    )

    return PeriodMetricsSchema(
        label=label,
        start_date=str(curve_df["date"].iloc[0]),
        end_date=str(curve_df["date"].iloc[-1]),
        n_trades=n_trades,
        total_return_gross=total_ret_gross,
        total_return_net=total_ret_net,
        annualized_return_net=ann_ret_net,
        sharpe_ratio=sharpe,
        max_drawdown=mdd,
        win_rate=win_rate,
        avg_trade_return_net=avg_trade_net,
        total_costs_inr=total_costs,
        benchmark_return=bench_ret,
        benchmark_max_drawdown=bench_mdd,
        excess_return_net=excess,
        status="ok" if n_trades >= 1 else "insufficient_sample",
    )


def run_backtest(
    events: Iterable[StrategyCandidateEvent],
    prices_df: pd.DataFrame,
    signals_df: pd.DataFrame,
    params: BacktestRequestSchema | None = None,
    benchmark_ticker: str = "NIFTY50",
    start_date: str | None = None,
    end_date: str | None = None,
) -> BacktestResultSchema:
    """
    Simulate long-only fixed-horizon strategy:
    - Signal evaluated at Close[D0] (requiring positive event + abn_vol_ratio[D0] >= threshold)
    - Entry strictly at Open[D0 + 1] (zero look-ahead on intraday/volume)
    - Exit at Close[D0 + holding_days]
    - Chronological IS/OOS split across the simulation date range
    """
    cfg = params or BacktestRequestSchema()
    warnings: list[str] = []

    calendar = NSETradingCalendar.from_prices_df(prices_df, benchmark_ticker=benchmark_ticker)
    if not calendar.dates:
        empty_metrics = _summarize_period("Empty", pd.DataFrame(), [], cfg.risk_free_rate_annual)
        return BacktestResultSchema(
            params=cfg,
            split_date=None,
            full_period=empty_metrics,
            in_sample=empty_metrics,
            out_of_sample=empty_metrics,
            warnings=["No benchmark price history available."],
        )

    # Build fast lookups for Open, Close, Benchmark Close, and AbnVolRatio
    open_piv = prices_df.pivot_table(index="date", columns="ticker", values="open", aggfunc="last")
    close_piv = prices_df.pivot_table(index="date", columns="ticker", values="close", aggfunc="last")
    open_map: dict[str, dict[str, float]] = {
        str(col): {str(dt): float(val) for dt, val in open_piv[col].dropna().items()}
        for col in open_piv.columns
    }
    close_map: dict[str, dict[str, float]] = {
        str(col): {str(dt): float(val) for dt, val in close_piv[col].dropna().items()}
        for col in close_piv.columns
    }
    sig_lookup: dict[tuple[str, str], float] = {}
    ret1d_lookup: dict[tuple[str, str], float] = {}
    if not signals_df.empty:
        tickers_arr = signals_df["ticker"].to_numpy()
        dates_arr = signals_df["date"].to_numpy()
        abn_arr = signals_df["abn_vol_ratio"].to_numpy() if "abn_vol_ratio" in signals_df.columns else [None] * len(signals_df)
        ret_arr = signals_df["ret_1d"].to_numpy() if "ret_1d" in signals_df.columns else [None] * len(signals_df)
        for t_val, d_val, av_val, r1_val in zip(tickers_arr, dates_arr, abn_arr, ret_arr):
            key = (str(t_val), str(d_val))
            if pd.notna(av_val):
                sig_lookup[key] = float(av_val)
            if pd.notna(r1_val):
                ret1d_lookup[key] = float(r1_val)

    # Determine simulation calendar window
    ev_list = [e for e in events if e.event_trading_date is not None]
    sim_start = start_date or (min((e.event_trading_date for e in ev_list), default=calendar.dates[0]))
    sim_end = end_date or calendar.dates[-1]
    sim_dates = [d for d in calendar.dates if sim_start <= d <= sim_end]
    if len(sim_dates) < 10:
        sim_dates = calendar.dates

    split_idx = max(1, min(len(sim_dates) - 1, int(len(sim_dates) * cfg.oos_split_ratio)))
    split_date = sim_dates[split_idx]

    # Pre-index qualifying signals by planned entry_date = D0 + 1 trading day
    signals_by_entry_date: dict[str, list[dict]] = {}
    for ev in sorted(ev_list, key=lambda x: (x.event_trading_date or "", x.published_at_ist)):
        d0 = ev.event_trading_date
        if not d0 or d0 < sim_dates[0] or d0 > sim_dates[-1]:
            continue
        if ev.direction != "positive" or ev.confidence < cfg.min_confidence:
            continue
        if ev.event_type not in cfg.allowed_event_types:
            continue
        abn_vol = sig_lookup.get((ev.ticker, d0))
        if abn_vol is None or abn_vol < cfg.min_abn_vol_ratio:
            continue
        if cfg.max_d0_return is not None:
            d0_ret = ret1d_lookup.get((ev.ticker, d0))
            if d0_ret is not None and d0_ret > cfg.max_d0_return:
                continue

        entry_date = calendar.shift_trading_days(d0, 1)
        exit_date = calendar.shift_trading_days(d0, cfg.holding_days)
        if not entry_date or not exit_date:
            continue
        if entry_date > sim_dates[-1] or exit_date > sim_dates[-1]:
            continue
        if exit_date < entry_date:
            continue

        signals_by_entry_date.setdefault(entry_date, []).append(
            {
                "event": ev,
                "d0": d0,
                "entry_date": entry_date,
                "exit_date": exit_date,
                "abn_vol": abn_vol,
            }
        )

    cash = float(cfg.initial_capital)
    open_positions: list[dict] = []
    completed_trades: list[TradeRecordSchema] = []
    equity_rows: list[dict] = []

    bench_series = close_piv[benchmark_ticker].reindex(sim_dates).ffill()
    bench_map: dict[str, float] = {str(dt): float(val) for dt, val in bench_series.items()}
    bench_start = float(bench_series.iloc[0])
    peak_equity = cash

    for today in sim_dates:
        # 1. Enter positions scheduled for today's Open
        for sig in signals_by_entry_date.get(today, []):
            ev: StrategyCandidateEvent = sig["event"]
            if len(open_positions) >= cfg.max_concurrent_positions:
                continue
            if any(p["ticker"] == ev.ticker for p in open_positions):
                continue
            entry_px = open_map.get(ev.ticker, {}).get(today)
            if entry_px is None or entry_px <= 0:
                continue

            # Current portfolio MTM equity at previous close / cash determines slot size
            mtm_open_val = sum(p["shares"] * p["last_close"] for p in open_positions)
            total_eq_approx = cash + mtm_open_val
            target_slot = total_eq_approx / cfg.max_concurrent_positions
            alloc = min(cash * 0.98, target_slot)  # keep slight cash buffer for buy costs
            if alloc <= 1000.0:
                continue

            buy_cost = calculate_buy_cost_inr(alloc, cfg.costs)
            if alloc + buy_cost > cash:
                alloc = alloc * 0.99
                buy_cost = calculate_buy_cost_inr(alloc, cfg.costs)
            if alloc + buy_cost > cash:
                continue

            shares = alloc / entry_px
            cash -= alloc + buy_cost
            open_positions.append(
                {
                    "ticker": ev.ticker,
                    "event": ev,
                    "d0": sig["d0"],
                    "entry_date": today,
                    "exit_date": sig["exit_date"],
                    "entry_px": entry_px,
                    "shares": shares,
                    "notional_entry": alloc,
                    "buy_cost": buy_cost,
                    "abn_vol": sig["abn_vol"],
                    "last_close": entry_px,
                    "peak_close": entry_px,
                }
            )

        # 2. Exit positions scheduled to close today (or stopped out by hard stop / trailing profit-lock)
        remaining: list[dict] = []
        for pos in open_positions:
            ticker = pos["event"].ticker
            cur_close_val = close_map.get(ticker, {}).get(today)
            cur_close = cur_close_val if cur_close_val is not None else pos["last_close"]
            pos["last_close"] = cur_close
            pos["peak_close"] = max(float(pos["peak_close"]), cur_close)

            hit_stop_loss = (
                cfg.stop_loss_pct is not None
                and cur_close <= pos["entry_px"] * (1.0 - cfg.stop_loss_pct / 100.0)
            )
            peak_gain_pct = ((pos["peak_close"] / pos["entry_px"]) - 1.0) * 100.0 if pos["entry_px"] > 0 else 0.0
            trail_armed = (
                cfg.trailing_activation_pct is not None
                and cfg.trailing_drop_pct is not None
                and peak_gain_pct >= cfg.trailing_activation_pct
            )
            hit_trailing = (
                trail_armed
                and cur_close <= pos["peak_close"] * (1.0 - cfg.trailing_drop_pct / 100.0)
            )

            if today >= pos["exit_date"] or hit_stop_loss or hit_trailing:
                sell_notional = pos["shares"] * cur_close
                sell_cost = calculate_sell_cost_inr(sell_notional, cfg.costs)
                cash += sell_notional - sell_cost
                total_cost = pos["buy_cost"] + sell_cost
                gross_ret = (cur_close / pos["entry_px"]) - 1.0
                net_pnl = (sell_notional - pos["notional_entry"]) - total_cost
                net_ret = net_pnl / pos["notional_entry"]
                ev_obj: StrategyCandidateEvent = pos["event"]
                split_label = "out_of_sample" if pos["entry_date"] >= split_date else "in_sample"
                completed_trades.append(
                    TradeRecordSchema(
                        event_id=ev_obj.event_id,
                        ticker=ev_obj.ticker,
                        event_type=ev_obj.event_type,
                        published_at_ist=ev_obj.published_at_ist,
                        event_trading_date=pos["d0"],
                        entry_date=pos["entry_date"],
                        exit_date=today,
                        entry_price=pos["entry_px"],
                        exit_price=cur_close,
                        shares=pos["shares"],
                        notional_entry=pos["notional_entry"],
                        abn_vol_ratio_d0=pos["abn_vol"],
                        confidence=ev_obj.confidence,
                        gross_return=gross_ret,
                        total_cost_inr=total_cost,
                        net_return=net_ret,
                        net_pnl_inr=net_pnl,
                        split=split_label,
                    )
                )
            else:
                remaining.append(pos)
        open_positions = remaining

        # 3. End-of-day mark-to-market equity
        open_mtm = sum(p["shares"] * p["last_close"] for p in open_positions)
        strat_eq = cash + open_mtm
        peak_equity = max(peak_equity, strat_eq)
        drawdown = (strat_eq / peak_equity) - 1.0 if peak_equity > 0 else 0.0
        bench_eq = cfg.initial_capital * (bench_map[today] / bench_start)
        split_label = "out_of_sample" if today >= split_date else "in_sample"
        equity_rows.append(
            {
                "date": today,
                "strategy_equity": strat_eq,
                "benchmark_equity": bench_eq,
                "drawdown": drawdown,
                "split": split_label,
            }
        )

    curve_df = pd.DataFrame(equity_rows)
    is_df = curve_df[curve_df["split"] == "in_sample"]
    oos_df = curve_df[curve_df["split"] == "out_of_sample"]
    is_trades = [t for t in completed_trades if t.split == "in_sample"]
    oos_trades = [t for t in completed_trades if t.split == "out_of_sample"]

    if len(completed_trades) < 5:
        warnings.append(f"Low trade count (n={len(completed_trades)}): strategy metrics may not be statistically robust.")
    if len(oos_trades) < 3:
        warnings.append(f"Small out-of-sample trade count (n={len(oos_trades)}): interpret OOS comparison cautiously.")

    return BacktestResultSchema(
        params=cfg,
        split_date=split_date,
        full_period=_summarize_period("Full Period", curve_df, completed_trades, cfg.risk_free_rate_annual),
        in_sample=_summarize_period("In-Sample", is_df, is_trades, cfg.risk_free_rate_annual),
        out_of_sample=_summarize_period("Out-of-Sample", oos_df, oos_trades, cfg.risk_free_rate_annual),
        equity_curve=[EquityPointSchema(**r) for r in equity_rows],
        trades=completed_trades,
        warnings=warnings,
    )
