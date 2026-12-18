"""Unit tests for deterministic position risk manager: stop-loss, trailing profit-lock, and news exit."""

from __future__ import annotations

from app.quant.risk_manager import build_trade_ideas, evaluate_position, is_severe_negative_event


def _base_pos(entry_time: str = "2026-12-18T10:00:00+05:30") -> dict:
    return {
        "id": 1,
        "ticker": "RELIANCE",
        "company": "Reliance Industries Limited",
        "quantity": 10.0,
        "entry_price": 1000.0,
        "entry_time_ist": entry_time,
        "peak_price": 1000.0,
        "peak_time_ist": entry_time,
        "max_loss_pct": 3.0,
        "trailing_activation_pct": 2.0,
        "trailing_drop_pct": 1.5,
        "max_holding_days": 10,
        "exit_on_negative_news": 1,
        "event_id": None,
        "notes": "",
    }


def test_max_loss_stop_loss_triggers_sell() -> None:
    pos = _base_pos()
    res = evaluate_position(pos, current_price=969.0, now_ist="2026-12-18T11:00:00+05:30")
    assert res["action"] == "SELL_STOP_LOSS"
    assert res["stop_loss_price"] == 970.0
    assert res["net_pnl_inr"] < 0


def test_peak_reached_then_drop_triggers_profit_lock_sell() -> None:
    pos = _base_pos()
    # 1. Price rallies +5% to 1050 -> peak updates, trailing profit-lock arms at 1050 * (1 - 0.015) = 1034.25
    step1 = evaluate_position(pos, current_price=1050.0, now_ist="2026-12-18T11:30:00+05:30")
    assert step1["action"] == "HOLD_TRAILING_ARMED"
    assert step1["peak_price"] == 1050.0
    assert step1["trailing_armed"] is True
    assert abs(step1["trailing_stop_price"] - 1034.25) < 1e-6

    # Persist peak into pos and pull back to 1033 (-1.62% from peak, still +3.3% above entry)
    pos["peak_price"] = step1["peak_price"]
    pos["peak_time_ist"] = step1["peak_time_ist"]
    step2 = evaluate_position(pos, current_price=1033.0, now_ist="2026-12-18T12:00:00+05:30")
    assert step2["action"] == "SELL_PROFIT_LOCK"
    assert step2["net_pnl_inr"] > 0
    assert step2["drop_from_peak_pct"] > 1.5


def test_no_premature_trailing_trigger_before_activation() -> None:
    pos = _base_pos()
    # Rises +1.0% (< 2.0% activation) to 1010, then pulls back to 990 (-1.98% from 1010)
    step1 = evaluate_position(pos, current_price=1010.0, now_ist="2026-12-18T10:30:00+05:30")
    assert step1["trailing_armed"] is False
    pos["peak_price"] = step1["peak_price"]
    step2 = evaluate_position(pos, current_price=990.0, now_ist="2026-12-18T11:00:00+05:30")
    assert step2["trailing_armed"] is False
    assert step2["action"] == "HOLD"


def test_breaking_negative_news_after_entry_triggers_exit() -> None:
    pos = _base_pos()
    neg = [{"title": "Penalty order issued against company", "published_at_ist": "2026-12-18T11:30:00+05:30"}]
    res = evaluate_position(pos, current_price=1002.0, now_ist="2026-12-18T11:45:00+05:30", negative_news_after_entry=neg)
    assert res["action"] == "SELL_NEGATIVE_NEWS"
    assert "Penalty order" in (res["negative_news_headline"] or "")


def test_same_day_entry_ignores_pre_entry_day_high_while_prior_day_uses_it() -> None:
    same_day = _base_pos(entry_time="2026-12-18T11:00:00+05:30")
    res_same = evaluate_position(
        same_day,
        current_price=1005.0,
        now_ist="2026-12-18T12:00:00+05:30",
        day_high=1060.0,
    )
    assert res_same["peak_price"] == 1005.0

    prior_day = _base_pos(entry_time="2026-12-17T11:00:00+05:30")
    res_prior = evaluate_position(
        prior_day,
        current_price=1005.0,
        now_ist="2026-12-18T12:00:00+05:30",
        day_high=1060.0,
    )
    assert res_prior["peak_price"] == 1060.0
    assert res_prior["action"] == "SELL_PROFIT_LOCK"


def test_severe_negative_event_and_trade_idea_recency_no_chase() -> None:
    assert is_severe_negative_event(
        {"direction": "negative", "event_type": "regulation", "confidence": 0.80, "sentiment_score": -0.40}
    )
    assert not is_severe_negative_event(
        {"direction": "negative", "event_type": "leadership", "confidence": 0.90, "sentiment_score": -0.40}
    )
    assert not is_severe_negative_event(
        {"direction": "negative", "event_type": "earnings", "confidence": 0.85, "sentiment_score": -0.30}
    )
    assert is_severe_negative_event(
        {"direction": "negative", "event_type": "earnings", "confidence": 0.85, "sentiment_score": -0.70}
    )

    stocks = [
        {
            "ticker": "RELIANCE",
            "company_name": "Reliance Industries Limited",
            "sector": "Energy",
            "latest_date": "2026-12-18",
            "live_price": 1300.0,
            "live_change_pct": 0.005,
            "live_abn_vol_ratio": 1.2,
            "mom_5d": 0.01,
            "mom_20d": 0.02,
            "rel_mom_20d": 0.01,
            "vol_20d": 0.20,
        },
        {
            "ticker": "TCS",
            "company_name": "Tata Consultancy Services Limited",
            "sector": "IT",
            "latest_date": "2026-12-18",
            "live_price": 3000.0,
            "live_change_pct": 0.005,
            "live_abn_vol_ratio": 1.1,
            "mom_5d": 0.01,
            "mom_20d": 0.01,
            "rel_mom_20d": 0.005,
            "vol_20d": 0.22,
        },
        {
            "ticker": "INFY",
            "company_name": "Infosys Limited",
            "sector": "IT",
            "latest_date": "2026-12-18",
            "live_price": 1500.0,
            "live_change_pct": 0.035,  # +3.5% today -> triggers no-chase guard
            "live_abn_vol_ratio": 1.8,
            "mom_5d": 0.04,
            "mom_20d": 0.05,
            "rel_mom_20d": 0.03,
            "vol_20d": 0.24,
        },
    ]
    events = [
        # 10-day-old severe negative news (> 3d lookback) -> must NOT mark RELIANCE AVOID
        {
            "id": 1,
            "ticker": "RELIANCE",
            "event_type": "regulation",
            "direction": "negative",
            "confidence": 0.90,
            "sentiment_score": -0.70,
            "published_at_ist": "2026-12-08T10:00:00+05:30",
            "key_catalyst": "Old penalty",
        },
        # 1-day-old severe negative news (<= 3d lookback) -> MUST mark TCS AVOID
        {
            "id": 2,
            "ticker": "TCS",
            "event_type": "regulation",
            "direction": "negative",
            "confidence": 0.85,
            "sentiment_score": -0.50,
            "published_at_ist": "2026-12-17T11:00:00+05:30",
            "key_catalyst": "Fresh regulatory order",
        },
        # 1-day-old strong M&A positive news, but INFY is +3.5% today -> downgraded to WATCH_SETUP
        {
            "id": 3,
            "ticker": "INFY",
            "event_type": "m_and_a",
            "direction": "positive",
            "confidence": 0.90,
            "sentiment_score": 0.75,
            "published_at_ist": "2026-12-17T11:00:00+05:30",
            "key_catalyst": "Strategic acquisition",
        },
    ]
    risk_cfg = {
        "capital_inr": 100000.0,
        "max_loss_pct": 3.0,
        "trailing_activation_pct": 2.0,
        "trailing_drop_pct": 1.5,
        "max_position_pct": 20.0,
        "news_lookback_days": 3,
    }
    ideas = {i["ticker"]: i for i in build_trade_ideas(stocks, events, risk_cfg, open_tickers=set())}
    assert ideas["RELIANCE"]["setup_status"] != "AVOID_NEGATIVE_NEWS"
    assert ideas["TCS"]["setup_status"] == "AVOID_NEGATIVE_NEWS"
    assert ideas["INFY"]["setup_status"] == "WATCH_SETUP"
    assert "no-chase" in ideas["INFY"]["why"].lower()
