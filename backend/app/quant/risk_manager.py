"""Deterministic position risk manager (stop-loss, trailing profit-lock, news exit) & live trade idea scorer."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.quant.costs import calculate_buy_cost_inr, calculate_sell_cost_inr
from app.schemas.quant import IndianCostConfigSchema


def _parse_dt(iso_str: str) -> datetime:
    return datetime.fromisoformat(str(iso_str))


def evaluate_position(
    pos: dict[str, Any],
    current_price: float,
    now_ist: str,
    negative_news_after_entry: list[dict[str, Any]] | None = None,
    cost_cfg: IndianCostConfigSchema | None = None,
    day_high: float | None = None,
) -> dict[str, Any]:
    """
    Evaluate an active long equity position against user-configured risk rules:
    1. Max Bearable Loss Stop-Loss (entry * (1 - max_loss_pct / 100))
    2. Peak-Reached Trailing Profit-Lock Stop (arms once peak >= entry * (1 + trailing_activation_pct / 100),
       triggers SELL when price drops >= trailing_drop_pct from peak)
    3. Breaking negative news after entry_time_ist
    4. Max holding days time exit
    """
    cfg = cost_cfg or IndianCostConfigSchema()
    neg_news = negative_news_after_entry or []

    entry_price = float(pos["entry_price"])
    qty = float(pos["quantity"])
    cur_px = max(float(current_price), 0.0)
    prev_peak = float(pos["peak_price"])

    entry_date = str(pos["entry_time_ist"])[:10]
    now_date = str(now_ist)[:10]

    candidate_peak = max(prev_peak, cur_px)
    # Only use day_high for prior-day entries so intraday pre-buy highs never create false peaks
    if entry_date < now_date and day_high is not None and float(day_high) > candidate_peak:
        candidate_peak = float(day_high)
    peak_updated = candidate_peak > prev_peak
    peak_time_ist = now_ist if peak_updated else str(pos["peak_time_ist"])

    entry_notional = entry_price * qty
    current_notional = cur_px * qty
    buy_cost = calculate_buy_cost_inr(entry_notional, cfg)
    est_sell_cost = calculate_sell_cost_inr(current_notional, cfg)
    gross_pnl_inr = current_notional - entry_notional
    net_pnl_inr = gross_pnl_inr - buy_cost - est_sell_cost
    gross_return_pct = ((cur_px / entry_price) - 1.0) * 100.0 if entry_price > 0 else 0.0
    net_return_pct = (net_pnl_inr / entry_notional) * 100.0 if entry_notional > 0 else 0.0

    peak_gain_pct = ((candidate_peak / entry_price) - 1.0) * 100.0 if entry_price > 0 else 0.0
    drop_from_peak_pct = ((candidate_peak - cur_px) / candidate_peak) * 100.0 if candidate_peak > 0 else 0.0

    max_loss_pct = float(pos["max_loss_pct"])
    trailing_activation_pct = float(pos["trailing_activation_pct"])
    trailing_drop_pct = float(pos["trailing_drop_pct"])
    max_holding_days = int(pos.get("max_holding_days", 10))
    exit_on_neg = bool(pos.get("exit_on_negative_news", True))

    stop_loss_price = entry_price * (1.0 - max_loss_pct / 100.0)
    trailing_activation_price = entry_price * (1.0 + trailing_activation_pct / 100.0)
    trailing_armed = peak_gain_pct >= trailing_activation_pct
    trailing_stop_price = (candidate_peak * (1.0 - trailing_drop_pct / 100.0)) if trailing_armed else None

    distance_to_stop_loss_pct = ((cur_px - stop_loss_price) / cur_px) * 100.0 if cur_px > 0 else 0.0
    distance_to_trailing_stop_pct = (
        ((cur_px - trailing_stop_price) / cur_px) * 100.0
        if (trailing_stop_price is not None and cur_px > 0)
        else None
    )

    dt_entry = _parse_dt(str(pos["entry_time_ist"]))
    dt_now = _parse_dt(now_ist)
    days_held = max(0, (dt_now.date() - dt_entry.date()).days)

    neg_headline = str(neg_news[0].get("title") or neg_news[0].get("key_catalyst") or "") if neg_news else None

    if cur_px <= stop_loss_price:
        action = "SELL_STOP_LOSS"
        severity = "danger"
        headline_advice = "SELL NOW — Max Loss Limit Hit"
        reason = (
            f"Current ₹{cur_px:,.2f} breached hard stop-loss ₹{stop_loss_price:,.2f} "
            f"(-{max_loss_pct:.1f}% limit). Est. net P&L after Indian charges: ₹{net_pnl_inr:+,.0f} ({net_return_pct:+.2f}%)."
        )
    elif trailing_armed and trailing_stop_price is not None and cur_px <= trailing_stop_price:
        action = "SELL_PROFIT_LOCK"
        severity = "profit_take"
        headline_advice = "SELL NOW — Lock Profit (Dropped from Peak)"
        reason = (
            f"Stock peaked at ₹{candidate_peak:,.2f} (+{peak_gain_pct:.2f}%) and pulled back -{drop_from_peak_pct:.2f}% "
            f"through your {trailing_drop_pct:.1f}% trailing stop (₹{trailing_stop_price:,.2f}). "
            f"Locking est. net P&L: ₹{net_pnl_inr:+,.0f} ({net_return_pct:+.2f}%)."
        )
    elif exit_on_neg and neg_news:
        action = "SELL_NEGATIVE_NEWS"
        severity = "warning"
        headline_advice = "SELL / REVIEW — Breaking Negative News"
        reason = (
            f"Negative news detected after entry: \"{neg_headline[:110]}\". "
            f"Current ₹{cur_px:,.2f}, est. net P&L ₹{net_pnl_inr:+,.0f} ({net_return_pct:+.2f}%)."
        )
    elif days_held >= max_holding_days:
        action = "SELL_TIME_EXIT"
        severity = "warning"
        headline_advice = "SELL — Max Holding Period Reached"
        reason = (
            f"Held {days_held} calendar days (limit {max_holding_days}d). "
            f"Current ₹{cur_px:,.2f}, est. net P&L ₹{net_pnl_inr:+,.0f} ({net_return_pct:+.2f}%)."
        )
    elif trailing_armed and trailing_stop_price is not None:
        action = "HOLD_TRAILING_ARMED"
        severity = "profit_hold"
        headline_advice = "HOLD — Trailing Profit-Lock Armed"
        reason = (
            f"Peak reached ₹{candidate_peak:,.2f} (+{peak_gain_pct:.2f}% >= +{trailing_activation_pct:.1f}% arm threshold). "
            f"Pull out if price drops to ₹{trailing_stop_price:,.2f} (-{trailing_drop_pct:.1f}% from peak); "
            f"cushion {distance_to_trailing_stop_pct:.2f}%."
        )
    elif distance_to_stop_loss_pct <= 1.0:
        action = "HOLD_NEAR_STOP"
        severity = "warning"
        headline_advice = "CAUTION — Approaching Stop-Loss"
        reason = (
            f"Current ₹{cur_px:,.2f} is only {distance_to_stop_loss_pct:.2f}% above hard stop-loss ₹{stop_loss_price:,.2f}. "
            f"Trailing profit-lock arms at ₹{trailing_activation_price:,.2f} (+{trailing_activation_pct:.1f}%)."
        )
    else:
        action = "HOLD"
        severity = "ok"
        headline_advice = "HOLD — Within Risk Limits"
        reason = (
            f"Current ₹{cur_px:,.2f} ({net_return_pct:+.2f}% net). Hard stop-loss at ₹{stop_loss_price:,.2f} "
            f"({distance_to_stop_loss_pct:.2f}% away); profit-lock arms at ₹{trailing_activation_price:,.2f} (+{trailing_activation_pct:.1f}%)."
        )

    return {
        "id": int(pos["id"]),
        "ticker": str(pos["ticker"]),
        "company": str(pos["company"]),
        "quantity": qty,
        "entry_price": entry_price,
        "entry_time_ist": str(pos["entry_time_ist"]),
        "current_price": cur_px,
        "peak_price": candidate_peak,
        "peak_time_ist": peak_time_ist,
        "peak_updated": peak_updated,
        "updated_peak_price": candidate_peak,
        "max_loss_pct": max_loss_pct,
        "trailing_activation_pct": trailing_activation_pct,
        "trailing_drop_pct": trailing_drop_pct,
        "max_holding_days": max_holding_days,
        "exit_on_negative_news": exit_on_neg,
        "stop_loss_price": stop_loss_price,
        "trailing_activation_price": trailing_activation_price,
        "trailing_armed": trailing_armed,
        "trailing_stop_price": trailing_stop_price,
        "distance_to_stop_loss_pct": distance_to_stop_loss_pct,
        "distance_to_trailing_stop_pct": distance_to_trailing_stop_pct,
        "peak_gain_pct": peak_gain_pct,
        "drop_from_peak_pct": drop_from_peak_pct,
        "gross_pnl_inr": gross_pnl_inr,
        "net_pnl_inr": net_pnl_inr,
        "gross_return_pct": gross_return_pct,
        "net_return_pct": net_return_pct,
        "buy_cost_inr": buy_cost,
        "est_sell_cost_inr": est_sell_cost,
        "days_held": days_held,
        "action": action,
        "severity": severity,
        "headline_advice": headline_advice,
        "reason": reason,
        "negative_news_headline": neg_headline,
        "event_id": pos.get("event_id"),
        "notes": str(pos.get("notes") or ""),
    }


def is_severe_negative_event(ev: dict[str, Any]) -> bool:
    """
    Return True only for materially severe negative corporate catalysts:
    - Regulatory / legal penalties or orders (conf >= 0.75, sentiment_score <= -0.35)
    - Severe earnings / M&A shocks (conf >= 0.80, sentiment_score <= -0.55)
    Excludes mild commentary, leadership tributes, and non-material items.
    """
    if str(ev.get("direction") or "") != "negative":
        return False
    ev_type = str(ev.get("event_type") or "")
    conf = float(ev.get("confidence", 0.0))
    sent = float(ev.get("sentiment_score", 0.0))
    if ev_type == "regulation":
        return conf >= 0.75 and sent <= -0.35
    if ev_type in ("earnings", "m_and_a"):
        return conf >= 0.80 and sent <= -0.55
    return False


def build_trade_ideas(
    watchlist_stocks: list[dict[str, Any]],
    events: list[dict[str, Any]],
    risk_cfg: dict[str, Any],
    open_tickers: set[str],
) -> list[dict[str, Any]]:
    """Score the 20 NSE watchlist stocks deterministically into actionable Buy / Watch / Avoid trade setups."""
    capital_inr = float(risk_cfg.get("capital_inr", 100_000.0))
    max_pos_pct = float(risk_cfg.get("max_position_pct", 20.0))
    max_loss_pct = float(risk_cfg.get("max_loss_pct", 3.0))
    trail_act_pct = float(risk_cfg.get("trailing_activation_pct", 2.0))
    trail_drop_pct = float(risk_cfg.get("trailing_drop_pct", 1.5))
    news_lookback_days = int(risk_cfg.get("news_lookback_days", 3))

    latest_event_by_ticker: dict[str, dict[str, Any]] = {}
    for ev in sorted(events, key=lambda e: (str(e.get("published_at_ist") or ""), int(e.get("id") or 0)), reverse=True):
        t = str(ev["ticker"])
        if t not in latest_event_by_ticker:
            latest_event_by_ticker[t] = ev

    ideas: list[dict[str, Any]] = []
    priority_rank = {"BUY_SETUP": 0, "WATCH_SETUP": 1, "AVOID_NEGATIVE_NEWS": 2, "NEUTRAL": 3}

    for stock in watchlist_stocks:
        ticker = str(stock["ticker"])
        entry_px = stock.get("live_price") if stock.get("live_price") is not None else stock.get("close")
        if entry_px is None or float(entry_px) <= 0:
            continue
        entry_px = float(entry_px)

        day_chg = stock.get("live_change_pct") if stock.get("live_change_pct") is not None else stock.get("ret_1d")
        abn_vol = stock.get("live_abn_vol_ratio") if stock.get("live_abn_vol_ratio") is not None else stock.get("abn_vol_ratio")
        mom_5d = stock.get("mom_5d")
        mom_20d = stock.get("mom_20d")
        rel_mom_20d = stock.get("rel_mom_20d")
        vol_20d = stock.get("vol_20d")

        suggested_qty = max(1, int((capital_inr * (max_pos_pct / 100.0)) // entry_px))
        stop_loss_px = entry_px * (1.0 - max_loss_pct / 100.0)
        trail_arm_px = entry_px * (1.0 + trail_act_pct / 100.0)
        max_risk_inr = suggested_qty * (entry_px - stop_loss_px)

        ev = latest_event_by_ticker.get(ticker)
        ev_dir = str(ev["direction"]) if ev else None
        ev_conf = float(ev.get("confidence", 0.0)) if ev else 0.0
        ev_sent = float(ev.get("sentiment_score", 0.0)) if ev else 0.0
        ev_type = str(ev["event_type"]) if ev else None
        ev_pub = str(ev["published_at_ist"]) if ev else None

        event_age_days: int | None = None
        is_fresh = False
        if ev and ev_pub:
            ref_date_str = str(stock.get("latest_date") or ev_pub[:10])[:10]
            try:
                event_age_days = max(
                    0,
                    (datetime.fromisoformat(ref_date_str).date() - datetime.fromisoformat(ev_pub[:10]).date()).days,
                )
                is_fresh = event_age_days <= news_lookback_days
            except Exception:
                is_fresh = False

        recent_severe_neg = bool(ev and is_fresh and is_severe_negative_event(ev))

        abn_v = float(abn_vol) if abn_vol is not None else 0.0
        m20 = float(mom_20d) if mom_20d is not None else 0.0
        m5 = float(mom_5d) if mom_5d is not None else 0.0
        rm20 = float(rel_mom_20d) if rel_mom_20d is not None else 0.0
        overextended_today = day_chg is not None and float(day_chg) > 0.025
        strong_pos_news = bool(
            ev
            and is_fresh
            and ev_dir == "positive"
            and ev_type in ("m_and_a", "earnings")
            and ev_conf >= 0.80
            and ev_sent >= 0.45
        )
        age_tag = f"{event_age_days}d ago" if event_age_days is not None else "recent"

        score = 50.0 + (m20 * 100.0) + (rm20 * 80.0) + (abn_v * 5.0)
        if recent_severe_neg:
            setup_status = "AVOID_NEGATIVE_NEWS"
            score -= 35.0
            entry_timing = "Do not enter long; wait for regulatory/earnings risk to clear"
            why = (
                f"Severe negative {ev_type} catalyst ({age_tag}, conf {ev_conf:.2f}, sent {ev_sent:+.2f}): "
                f"\"{(ev.get('key_catalyst') or ev.get('title') or '')[:90]}\". "
                f"20D mom {m20 * 100:+.1f}%, AbnVol {abn_v:.2f}x."
            )
        elif (strong_pos_news and m20 > -0.03) and not overextended_today:
            setup_status = "BUY_SETUP"
            score += 25.0 + (ev_conf * 10.0)
            entry_timing = f"Enter with stop-loss ₹{stop_loss_px:.1f}; post-close news enters next Open[D0+1]"
            why = (
                f"Fresh {ev_type} catalyst ({age_tag}, conf {ev_conf:.2f}, sent {ev_sent:+.2f}), "
                f"AbnVol {abn_v:.2f}x, 20D mom {m20 * 100:+.1f}%: "
                f"\"{(ev.get('key_catalyst') or ev.get('title') or '')[:85]}\"."
            )
        elif (m20 > 0.03 and rm20 > 0.02 and m5 > 0 and abn_v >= 1.0) and not overextended_today:
            setup_status = "BUY_SETUP"
            score += 18.0
            entry_timing = f"Trend + Nifty outperformance setup; enter with stop-loss ₹{stop_loss_px:.1f}"
            why = (
                f"Strong trend vs Nifty: 20D mom {m20 * 100:+.1f}%, rel mom {rm20 * 100:+.1f}%, "
                f"5D {m5 * 100:+.1f}%, AbnVol {abn_v:.2f}x (no severe negative news in {news_lookback_days}d)."
            )
        elif overextended_today and (strong_pos_news or (m20 > 0.03 and rm20 > 0.02)):
            setup_status = "WATCH_SETUP"
            score += 10.0
            entry_timing = f"Extended today ({float(day_chg) * 100:+.1f}%); avoid chasing spike—wait for pullback"
            why = (
                f"Bullish tape/news but already up {float(day_chg) * 100:+.1f}% today (no-chase guard). "
                f"20D mom {m20 * 100:+.1f}%, AbnVol {abn_v:.2f}x."
            )
        elif (ev and is_fresh and ev_dir == "positive" and ev_conf >= 0.70) or (m5 > 0 and m20 > 0):
            setup_status = "WATCH_SETUP"
            score += 6.0
            entry_timing = "Wait for high-conviction catalyst or stronger trend confirmation"
            why = (
                f"Constructive setup (5D {m5 * 100:+.1f}%, 20D {m20 * 100:+.1f}%, AbnVol {abn_v:.2f}x)"
                + (
                    f" with fresh {ev_type} news ({age_tag}, conf {ev_conf:.2f}, sent {ev_sent:+.2f})."
                    if (ev and is_fresh and ev_dir == "positive")
                    else "."
                )
            )
        else:
            setup_status = "NEUTRAL"
            entry_timing = "No actionable catalyst/trend edge right now"
            why = (
                f"Mixed/flat tape: 20D mom {m20 * 100:+.1f}%, rel vs Nifty {rm20 * 100:+.1f}%, "
                f"AbnVol {abn_v:.2f}x."
            )

        ideas.append(
            {
                "ticker": ticker,
                "company_name": str(stock["company_name"]),
                "sector": str(stock["sector"]),
                "setup_status": setup_status,
                "score": round(score, 2),
                "already_held": ticker in open_tickers,
                "live_price": entry_px,
                "day_change_pct": float(day_chg) if day_chg is not None else None,
                "abn_vol_ratio": float(abn_vol) if abn_vol is not None else None,
                "mom_20d": float(mom_20d) if mom_20d is not None else None,
                "rel_mom_20d": float(rel_mom_20d) if rel_mom_20d is not None else None,
                "vol_20d": float(vol_20d) if vol_20d is not None else None,
                "suggested_qty": suggested_qty,
                "stop_loss_price": round(stop_loss_px, 2),
                "trailing_activation_price": round(trail_arm_px, 2),
                "trailing_drop_pct": trail_drop_pct,
                "max_risk_inr": round(max_risk_inr, 2),
                "entry_timing": entry_timing,
                "why": why,
                "latest_event_id": int(ev["id"]) if ev and ev.get("id") is not None else None,
                "latest_event_headline": str(ev.get("title") or ev.get("key_catalyst") or "") if ev else None,
                "latest_event_direction": ev_dir,
            }
        )

    ideas.sort(key=lambda x: (priority_rank.get(x["setup_status"], 9), -x["score"]))
    return ideas
