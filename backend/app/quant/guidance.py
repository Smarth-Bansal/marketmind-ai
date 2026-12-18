"""Deterministic live research signal & hypothesis guidance engine (zero LLM calls, zero look-ahead)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from app.quant.event_study import (
    EventStudyInputEvent,
    _car_for_horizon,
    _compute_single_event_ar,
    _prepare_returns_matrix,
)

QUALIFIES_LONG = "QUALIFIES_LONG_HYPOTHESIS"
WATCH_VOLUME = "WATCH_VOLUME_UNCONFIRMED"
NEGATIVE_CAUTION = "NEGATIVE_CATALYST_CAUTION"
NEUTRAL_LOW_CONF = "NEUTRAL_OR_LOW_CONFIDENCE"


def _to_es_event(row: dict[str, Any]) -> EventStudyInputEvent:
    return EventStudyInputEvent(
        event_id=int(row["id"]) if row.get("id") is not None else None,
        ticker=str(row["ticker"]),
        company=str(row.get("company") or row["ticker"]),
        event_type=str(row["event_type"]),
        direction=str(row["direction"]),
        published_at_ist=str(row["published_at_ist"]),
        event_trading_date=row.get("event_trading_date"),
        key_catalyst=str(row.get("key_catalyst") or ""),
        confidence=float(row.get("confidence", 0.0)),
    )


def build_live_signal_guidance(
    events: list[dict[str, Any]],
    prices_df: pd.DataFrame,
    signals_df: pd.DataFrame,
    live_quotes: dict[str, dict[str, Any]] | None = None,
    min_abn_vol_ratio: float = 1.5,
    min_confidence: float = 0.70,
    allowed_event_types: tuple[str, ...] = ("earnings", "regulation", "m_and_a", "leadership", "sector"),
    limit: int = 30,
    benchmark_ticker: str = "NIFTY50",
) -> list[dict[str, Any]]:
    """
    Evaluate recent events against deterministic signal rules & strictly prior historical cohorts.

    Zero look-ahead:
    - Historical cohorts filter strictly on cand.published_at_ist < target.published_at_ist.
    - Trailing 20d baseline volume uses only [t-20, t-1] via shift(1).
    """
    if not events:
        return []

    quotes = live_quotes or {}

    # Build fast signal lookups
    sig_by_key: dict[tuple[str, str], dict[str, float | None]] = {}
    latest_by_ticker: dict[str, dict[str, float | None]] = {}
    trailing_vol_mean_by_ticker: dict[str, float] = {}

    if signals_df is not None and not signals_df.empty:
        sig_sorted = signals_df.sort_values(["ticker", "date"])
        for ticker, grp in sig_sorted.groupby("ticker", sort=False):
            t_str = str(ticker)
            prev_vol_mean = grp["volume"].astype(float).shift(1).rolling(20, min_periods=15).mean()
            valid_means = prev_vol_mean.dropna()
            if not valid_means.empty and float(valid_means.iloc[-1]) > 0:
                trailing_vol_mean_by_ticker[t_str] = float(valid_means.iloc[-1])

            for _, r in grp.iterrows():
                entry = {
                    "close": None if pd.isna(r.get("close")) else float(r["close"]),
                    "ret_1d": None if pd.isna(r.get("ret_1d")) else float(r["ret_1d"]),
                    "abn_vol_ratio": None if pd.isna(r.get("abn_vol_ratio")) else float(r["abn_vol_ratio"]),
                    "vol_20d": None if pd.isna(r.get("vol_20d")) else float(r["vol_20d"]),
                    "mom_20d": None if pd.isna(r.get("mom_20d")) else float(r["mom_20d"]),
                }
                sig_by_key[(t_str, str(r["date"]))] = entry
                latest_by_ticker[t_str] = entry

    # Precompute single-event abnormal returns once for fast prior-cohort lookups
    ar_records: list[dict[str, Any]] = []
    if prices_df is not None and not prices_df.empty and benchmark_ticker in set(prices_df["ticker"].astype(str)):
        rets, bench_rets = _prepare_returns_matrix(prices_df, benchmark_ticker=benchmark_ticker)
        abn_lookup = {k: v["abn_vol_ratio"] for k, v in sig_by_key.items()}
        for ev in events:
            es_ev = _to_es_event(ev)
            rec, err = _compute_single_event_ar(
                es_ev,
                rets=rets,
                bench_rets=bench_rets,
                signals_lookup=abn_lookup,
            )
            if err is None and rec is not None:
                ar_records.append(rec)

    sorted_events = sorted(
        events,
        key=lambda e: (str(e.get("published_at_ist") or ""), int(e.get("id") or 0)),
        reverse=True,
    )[: max(limit, 0)]

    guidance_items: list[dict[str, Any]] = []
    for ev in sorted_events:
        ticker = str(ev["ticker"])
        ev_type = str(ev["event_type"])
        direction = str(ev["direction"])
        conf = float(ev.get("confidence", 0.0))
        pub_ist = str(ev["published_at_ist"])
        d0 = ev.get("event_trading_date")
        align_rule = ev.get("alignment_rule")

        d0_sig = sig_by_key.get((ticker, d0), {}) if d0 else {}
        latest_sig = latest_by_ticker.get(ticker, {})
        ret_1d_d0 = d0_sig.get("ret_1d")
        abn_vol_d0 = d0_sig.get("abn_vol_ratio")
        vol_20d = d0_sig.get("vol_20d") if d0_sig.get("vol_20d") is not None else latest_sig.get("vol_20d")
        mom_20d = d0_sig.get("mom_20d") if d0_sig.get("mom_20d") is not None else latest_sig.get("mom_20d")

        # Live quote check
        q = quotes.get(ticker)
        live_price: float | None = float(q["live_price"]) if q and q.get("live_price") is not None else None
        live_change_pct: float | None = float(q["live_change_pct"]) if q and q.get("live_change_pct") is not None else None
        live_abn_vol_ratio: float | None = None
        if q and q.get("live_volume") is not None and trailing_vol_mean_by_ticker.get(ticker, 0.0) > 0:
            q_date = q.get("quote_date")
            if d0 is None or q_date == d0:
                live_abn_vol_ratio = float(q["live_volume"]) / trailing_vol_mean_by_ticker[ticker]

        effective_abn_vol = abn_vol_d0 if abn_vol_d0 is not None else live_abn_vol_ratio

        # Strictly prior historical cohort: cand.published_at_ist < ev.published_at_ist
        prior_car_0_1: list[float] = []
        prior_car_0_5: list[float] = []
        for rec in ar_records:
            cand: EventStudyInputEvent = rec["event"]
            if cand.published_at_ist < pub_ist and cand.event_type == ev_type and cand.direction == direction:
                c01 = _car_for_horizon(rec["ar_by_tau"], 0, 1)
                c05 = _car_for_horizon(rec["ar_by_tau"], 0, 5)
                if c01 is not None:
                    prior_car_0_1.append(c01)
                if c05 is not None:
                    prior_car_0_5.append(c05)

        cohort_n = len(prior_car_0_5) if prior_car_0_5 else len(prior_car_0_1)
        mean_car_0_1 = float(np.mean(prior_car_0_1)) if prior_car_0_1 else None
        mean_car_0_5 = float(np.mean(prior_car_0_5)) if prior_car_0_5 else None
        win_rate_0_5 = float(np.mean(np.array(prior_car_0_5) > 0.0)) if prior_car_0_5 else None
        p_val_0_5: float | None = None
        if len(prior_car_0_5) >= 5:
            t_res = stats.ttest_1samp(np.array(prior_car_0_5, dtype=float), popmean=0.0)
            if not np.isnan(t_res.pvalue):
                p_val_0_5 = float(t_res.pvalue)
        cohort_status = "ok" if len(prior_car_0_5) >= 5 else "insufficient_sample"

        # Deterministic signal status
        if (
            direction == "positive"
            and conf >= min_confidence
            and ev_type in allowed_event_types
            and effective_abn_vol is not None
            and effective_abn_vol >= min_abn_vol_ratio
        ):
            signal_status = QUALIFIES_LONG
        elif direction == "positive" and conf >= min_confidence and ev_type in allowed_event_types:
            signal_status = WATCH_VOLUME
        elif direction == "negative" and conf >= min_confidence:
            signal_status = NEGATIVE_CAUTION
        else:
            signal_status = NEUTRAL_LOW_CONF

        # Deterministic rationale citing exact computed values only
        vol_txt = f"{effective_abn_vol:.2f}x" if effective_abn_vol is not None else "unavailable"
        car_txt = f"{mean_car_0_5 * 100:+.2f}%" if mean_car_0_5 is not None else "N/A"
        wr_txt = f"{win_rate_0_5 * 100:.0f}%" if win_rate_0_5 is not None else "N/A"
        v20_txt = f"{vol_20d * 100:.1f}%" if vol_20d is not None else "N/A"

        if signal_status == QUALIFIES_LONG:
            rationale = (
                f"Meets long-only strategy rule: positive {ev_type} catalyst (conf {conf:.2f} >= {min_confidence:.2f}) "
                f"with confirmed abnormal volume ({vol_txt} >= {min_abn_vol_ratio:.1f}x). "
                f"Prior cohort (N={cohort_n}): mean CAR[0,+5]={car_txt}, win rate={wr_txt}; "
                f"20D ann. vol={v20_txt}. Backtest protocol enters strictly at Open[D0+1]."
            )
        elif signal_status == WATCH_VOLUME:
            rationale = (
                f"Positive {ev_type} catalyst (conf {conf:.2f} >= {min_confidence:.2f}), but D0 abnormal volume "
                f"({vol_txt}) is below the {min_abn_vol_ratio:.1f}x confirmation threshold. "
                f"Prior cohort (N={cohort_n}): mean CAR[0,+5]={car_txt}, win rate={wr_txt}; 20D ann. vol={v20_txt}."
            )
        elif signal_status == NEGATIVE_CAUTION:
            rationale = (
                f"Negative {ev_type} catalyst (conf {conf:.2f} >= {min_confidence:.2f}) with abnormal volume {vol_txt}; "
                f"excluded from long-only strategy. Prior cohort (N={cohort_n}): mean CAR[0,+5]={car_txt}, "
                f"win rate={wr_txt}; 20D ann. vol={v20_txt}."
            )
        else:
            rationale = (
                f"{direction.capitalize()} {ev_type} item (conf {conf:.2f}, abnormal volume {vol_txt}) does not trigger "
                f"a strategy hypothesis under current thresholds (conf >= {min_confidence:.2f}, AbnVol >= {min_abn_vol_ratio:.1f}x)."
            )

        risk_flags: list[str] = []
        if cohort_n < 5:
            risk_flags.append(f"Small prior cohort (N={cohort_n} < 5): statistically inconclusive.")
        if vol_20d is not None and vol_20d > 0.35:
            risk_flags.append(f"Elevated 20D annualized volatility ({vol_20d * 100:.1f}%).")
        if align_rule in ("post_close_next_session", "holiday_next_session", "coarse_next_session"):
            risk_flags.append(f"Timestamp aligned to next NSE session ({align_rule}).")
        if d0 is None:
            risk_flags.append("D0 trading bar not yet finalized in Parquet cache; using latest quote snapshot if available.")

        guidance_items.append(
            {
                "event_id": int(ev["id"]),
                "ticker": ticker,
                "company": str(ev.get("company") or ticker),
                "event_type": ev_type,
                "direction": direction,
                "confidence": conf,
                "title": str(ev.get("title") or ev.get("key_catalyst") or ""),
                "key_catalyst": str(ev.get("key_catalyst") or ""),
                "source_name": str(ev.get("source_name") or ""),
                "source_link": str(ev.get("source_link") or ""),
                "published_at_ist": pub_ist,
                "event_trading_date": d0,
                "alignment_rule": align_rule,
                "signal_status": signal_status,
                "live_price": live_price,
                "live_change_pct": live_change_pct,
                "ret_1d_d0": ret_1d_d0,
                "abn_vol_ratio_d0": abn_vol_d0,
                "live_abn_vol_ratio": live_abn_vol_ratio,
                "effective_abn_vol_ratio": effective_abn_vol,
                "vol_20d": vol_20d,
                "mom_20d": mom_20d,
                "cohort_n": cohort_n,
                "cohort_mean_car_0_1": mean_car_0_1,
                "cohort_mean_car_0_5": mean_car_0_5,
                "cohort_win_rate_0_5": win_rate_0_5,
                "cohort_p_value_0_5": p_val_0_5,
                "cohort_status": cohort_status,
                "rationale": rationale,
                "risk_flags": risk_flags,
            }
        )

    return guidance_items
