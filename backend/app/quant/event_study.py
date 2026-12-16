"""Market-model event study engine with strict estimation-window separation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
import pandas as pd
from scipy import stats

from app.schemas.quant import (
    EventStudyPointSchema,
    EventStudyResultSchema,
    HorizonStatSchema,
    SimilarEventSummarySchema,
)

DEFAULT_HORIZONS: list[tuple[str, int, int]] = [
    ("[-5, -1]", -5, -1),  # Pre-event leakage diagnostic
    ("[0, 0]", 0, 0),
    ("[0, +1]", 0, 1),
    ("[0, +3]", 0, 3),
    ("[0, +5]", 0, 5),
    ("[0, +10]", 0, 10),
]


@dataclass(frozen=True)
class EventStudyInputEvent:
    event_id: int | None
    ticker: str
    company: str
    event_type: str
    direction: str
    published_at_ist: str
    event_trading_date: str | None
    key_catalyst: str = ""
    confidence: float = 1.0


def _prepare_returns_matrix(prices_df: pd.DataFrame, benchmark_ticker: str = "NIFTY50") -> tuple[pd.DataFrame, pd.Series]:
    """Return wide simple-return DataFrame (index=date, columns=ticker) and benchmark series."""
    piv = prices_df.pivot_table(index="date", columns="ticker", values="adj_close", aggfunc="last").sort_index()
    rets = piv.pct_change(1)
    if benchmark_ticker not in rets.columns:
        raise ValueError(f"Benchmark ticker '{benchmark_ticker}' not found in prices data.")
    bench_rets = rets[benchmark_ticker].dropna()
    rets = rets.loc[bench_rets.index]
    return rets, bench_rets


def _compute_single_event_ar(
    event: EventStudyInputEvent,
    rets: pd.DataFrame,
    bench_rets: pd.Series,
    signals_lookup: dict[tuple[str, str], float | None],
    est_start: int = -120,
    est_end: int = -11,
    ev_start: int = -5,
    ev_end: int = 10,
    min_est_obs: int = 60,
) -> tuple[dict | None, str | None]:
    """Estimate market model strictly on [est_start, est_end] (ending <= -11) and compute AR on [ev_start, ev_end]."""
    assert est_end < ev_start, "Estimation window must strictly end before event window!"
    if not event.event_trading_date:
        return None, "missing_event_date"
    if event.ticker not in rets.columns:
        return None, "unknown_ticker_prices"

    dates = list(rets.index)
    if event.event_trading_date not in rets.index:
        return None, "event_date_not_in_benchmark_calendar"

    d0_idx = dates.index(event.event_trading_date)
    if d0_idx + est_start < 0:
        return None, "insufficient_estimation_history"

    # Estimation slice strictly before event window
    est_slice = slice(d0_idx + est_start, d0_idx + est_end + 1)
    stock_est = rets[event.ticker].iloc[est_slice]
    mkt_est = bench_rets.iloc[est_slice]
    paired = pd.DataFrame({"ri": stock_est, "rm": mkt_est}).dropna()
    if len(paired) < min_est_obs:
        return None, "insufficient_estimation_history"

    rm_var = float(np.var(paired["rm"].to_numpy(), ddof=1))
    if rm_var <= 0:
        return None, "zero_benchmark_variance"

    slope, intercept, _, _, _ = stats.linregress(paired["rm"].to_numpy(), paired["ri"].to_numpy())
    alpha = float(intercept)
    beta = float(slope)

    ar_by_tau: dict[int, float] = {}
    for tau in range(ev_start, ev_end + 1):
        idx = d0_idx + tau
        if 0 <= idx < len(dates):
            ri = rets[event.ticker].iloc[idx]
            rm = bench_rets.iloc[idx]
            if pd.notna(ri) and pd.notna(rm):
                expected = alpha + beta * float(rm)
                ar_by_tau[tau] = float(ri) - expected

    if 0 not in ar_by_tau:
        return None, "missing_d0_return"

    abn_vol_d0 = signals_lookup.get((event.ticker, event.event_trading_date))
    return {
        "event": event,
        "alpha": alpha,
        "beta": beta,
        "ar_by_tau": ar_by_tau,
        "abn_vol_d0": abn_vol_d0,
    }, None


def _car_for_horizon(ar_by_tau: dict[int, float], tau_start: int, tau_end: int) -> float | None:
    vals = [ar_by_tau[t] for t in range(tau_start, tau_end + 1) if t in ar_by_tau]
    expected_len = tau_end - tau_start + 1
    if len(vals) < expected_len:
        return None
    return float(sum(vals))


def run_event_study(
    events: Iterable[EventStudyInputEvent],
    prices_df: pd.DataFrame,
    signals_df: pd.DataFrame | None = None,
    target_event: EventStudyInputEvent | None = None,
    cohort_label: str = "Selected Events",
    benchmark_ticker: str = "NIFTY50",
    est_window: tuple[int, int] = (-120, -11),
    ev_window: tuple[int, int] = (-5, 10),
    min_est_obs: int = 60,
    min_sample_size: int = 5,
) -> EventStudyResultSchema:
    """Run deterministic market-model event study over a cohort (and optional target event)."""
    rets, bench_rets = _prepare_returns_matrix(prices_df, benchmark_ticker=benchmark_ticker)
    signals_lookup: dict[tuple[str, str], float | None] = {}
    if signals_df is not None and not signals_df.empty:
        for _, row in signals_df.iterrows():
            val = row.get("abn_vol_ratio")
            signals_lookup[(str(row["ticker"]), str(row["date"]))] = None if pd.isna(val) else float(val)

    event_list = list(events)
    valid_records: list[dict] = []
    excluded: dict[str, int] = {}

    for ev in event_list:
        rec, err = _compute_single_event_ar(
            ev,
            rets=rets,
            bench_rets=bench_rets,
            signals_lookup=signals_lookup,
            est_start=est_window[0],
            est_end=est_window[1],
            ev_start=ev_window[0],
            ev_end=ev_window[1],
            min_est_obs=min_est_obs,
        )
        if err is not None:
            excluded[err] = excluded.get(err, 0) + 1
        elif rec is not None:
            valid_records.append(rec)

    # Single-event detail if target_event provided
    single_alpha: float | None = None
    single_beta: float | None = None
    single_abn_vol: float | None = None
    single_horizons: dict[str, float | None] = {}
    similar_past: list[SimilarEventSummarySchema] = []
    warnings: list[str] = []

    if target_event is not None:
        t_rec, t_err = _compute_single_event_ar(
            target_event,
            rets=rets,
            bench_rets=bench_rets,
            signals_lookup=signals_lookup,
            est_start=est_window[0],
            est_end=est_window[1],
            ev_start=ev_window[0],
            ev_end=ev_window[1],
            min_est_obs=min_est_obs,
        )
        if t_err:
            warnings.append(f"Target event excluded from market-model study: {t_err}")
        elif t_rec is not None:
            single_alpha = t_rec["alpha"]
            single_beta = t_rec["beta"]
            single_abn_vol = t_rec["abn_vol_d0"]
            for h_name, ts, te in DEFAULT_HORIZONS:
                single_horizons[h_name] = _car_for_horizon(t_rec["ar_by_tau"], ts, te)

        # Strictly prior similar past events (published_at_ist < target.published_at_ist)
        for rec in valid_records:
            cand: EventStudyInputEvent = rec["event"]
            if cand.published_at_ist < target_event.published_at_ist and (
                cand.event_type == target_event.event_type and cand.direction == target_event.direction
            ):
                similar_past.append(
                    SimilarEventSummarySchema(
                        event_id=cand.event_id,
                        ticker=cand.ticker,
                        company=cand.company,
                        event_type=cand.event_type,
                        direction=cand.direction,
                        published_at_ist=cand.published_at_ist,
                        event_trading_date=cand.event_trading_date,
                        key_catalyst=cand.key_catalyst,
                        abn_vol_ratio_d0=rec["abn_vol_d0"],
                        car_0_1=_car_for_horizon(rec["ar_by_tau"], 0, 1),
                        car_0_5=_car_for_horizon(rec["ar_by_tau"], 0, 5),
                    )
                )
        similar_past.sort(key=lambda x: x.published_at_ist, reverse=True)

    # Cohort AR/CAR curve across [ev_start, ev_end]
    curve: list[EventStudyPointSchema] = []
    # Compute cumulative AR from tau=0 forward and pre-event from tau=ev_start
    for tau in range(ev_window[0], ev_window[1] + 1):
        ars = [r["ar_by_tau"][tau] for r in valid_records if tau in r["ar_by_tau"]]
        if tau < 0:
            cars = [
                _car_for_horizon(r["ar_by_tau"], ev_window[0], tau)
                for r in valid_records
            ]
        else:
            cars = [
                _car_for_horizon(r["ar_by_tau"], 0, tau)
                for r in valid_records
            ]
        cars_clean = [c for c in cars if c is not None]
        curve.append(
            EventStudyPointSchema(
                tau=tau,
                mean_ar=float(np.mean(ars)) if ars else None,
                mean_car=float(np.mean(cars_clean)) if cars_clean else None,
                median_car=float(np.median(cars_clean)) if cars_clean else None,
                n_events=len(ars),
            )
        )

    # Horizon significance statistics
    horizon_stats: list[HorizonStatSchema] = []
    for h_name, ts, te in DEFAULT_HORIZONS:
        cars = [_car_for_horizon(r["ar_by_tau"], ts, te) for r in valid_records]
        cars_arr = np.array([c for c in cars if c is not None], dtype=float)
        n = int(len(cars_arr))
        if n == 0:
            horizon_stats.append(
                HorizonStatSchema(
                    horizon=h_name,
                    tau_start=ts,
                    tau_end=te,
                    n_events=0,
                    mean_car=None,
                    median_car=None,
                    std_car=None,
                    win_rate=None,
                    t_stat=None,
                    p_value=None,
                    wilcoxon_stat=None,
                    wilcoxon_p_value=None,
                    status="insufficient_sample",
                    is_significant_5pct=None,
                )
            )
            continue

        mean_c = float(np.mean(cars_arr))
        med_c = float(np.median(cars_arr))
        std_c = float(np.std(cars_arr, ddof=1)) if n > 1 else None
        win_r = float(np.mean(cars_arr > 0.0))

        if n < min_sample_size:
            horizon_stats.append(
                HorizonStatSchema(
                    horizon=h_name,
                    tau_start=ts,
                    tau_end=te,
                    n_events=n,
                    mean_car=mean_c,
                    median_car=med_c,
                    std_car=std_c,
                    win_rate=win_r,
                    t_stat=None,
                    p_value=None,
                    wilcoxon_stat=None,
                    wilcoxon_p_value=None,
                    status="insufficient_sample",
                    is_significant_5pct=None,
                )
            )
            continue

        t_res = stats.ttest_1samp(cars_arr, popmean=0.0)
        t_stat = None if np.isnan(t_res.statistic) else float(t_res.statistic)
        p_val = None if np.isnan(t_res.pvalue) else float(t_res.pvalue)

        w_stat: float | None = None
        w_pval: float | None = None
        if np.any(cars_arr != 0.0):
            try:
                w_res = stats.wilcoxon(cars_arr)
                w_stat = float(w_res.statistic)
                w_pval = float(w_res.pvalue)
            except Exception:
                pass

        horizon_stats.append(
            HorizonStatSchema(
                horizon=h_name,
                tau_start=ts,
                tau_end=te,
                n_events=n,
                mean_car=mean_c,
                median_car=med_c,
                std_car=std_c,
                win_rate=win_r,
                t_stat=t_stat,
                p_value=p_val,
                wilcoxon_stat=w_stat,
                wilcoxon_p_value=w_pval,
                status="ok",
                is_significant_5pct=(p_val < 0.05) if p_val is not None else None,
            )
        )

    if len(valid_records) < min_sample_size:
        warnings.append(
            f"Small sample size (n={len(valid_records)} < {min_sample_size}): significance tests suppressed."
        )

    return EventStudyResultSchema(
        target_event_id=target_event.event_id if target_event else None,
        cohort_label=cohort_label,
        estimation_window=est_window,
        event_window=ev_window,
        n_requested=len(event_list),
        n_valid=len(valid_records),
        excluded_reasons=excluded,
        single_event_alpha=single_alpha,
        single_event_beta=single_beta,
        single_event_abn_vol_d0=single_abn_vol,
        single_event_horizons=single_horizons,
        curve=curve,
        horizons=horizon_stats,
        similar_past_events=similar_past[:20],
        warnings=warnings,
    )
