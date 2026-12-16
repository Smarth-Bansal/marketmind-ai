"""NSE trading calendar and look-ahead-free IST event timestamp alignment."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
NSE_OPEN_TIME = time(9, 15)


def parse_cutoff_time(cutoff_hhmm: str) -> time:
    parts = cutoff_hhmm.strip().split(":")
    return time(int(parts[0]), int(parts[1]))


class NSETradingCalendar:
    """Sorted NSE trading dates derived from observed index/market bars."""

    def __init__(self, trading_dates: list[str]) -> None:
        self.dates = sorted(set(trading_dates))
        self._index_by_date = {d: i for i, d in enumerate(self.dates)}

    @classmethod
    def from_prices_df(cls, prices_df: pd.DataFrame, benchmark_ticker: str = "NIFTY50") -> "NSETradingCalendar":
        if prices_df.empty:
            return cls([])
        bench = prices_df[prices_df["ticker"] == benchmark_ticker]["date"].dropna().astype(str).tolist()
        if bench:
            return cls(bench)
        return cls(prices_df["date"].dropna().astype(str).tolist())

    def is_trading_day(self, date_str: str) -> bool:
        return date_str in self._index_by_date

    def index_of(self, date_str: str) -> int | None:
        return self._index_by_date.get(date_str)

    def date_at(self, idx: int) -> str | None:
        if 0 <= idx < len(self.dates):
            return self.dates[idx]
        return None

    def next_trading_day(self, date_str: str, strictly_after: bool = True) -> str | None:
        """Return first trading date >= date_str (or > date_str when strictly_after=True)."""
        if not self.dates:
            return None
        pos = bisect_right(self.dates, date_str) if strictly_after else bisect_left(self.dates, date_str)
        if pos >= len(self.dates):
            return None
        return self.dates[pos]

    def shift_trading_days(self, date_str: str, offset: int) -> str | None:
        idx = self.index_of(date_str)
        if idx is None:
            return None
        return self.date_at(idx + offset)


def align_event_to_trading_day(
    published_at_ist: str,
    calendar: NSETradingCalendar,
    timestamp_precision: str = "exact",
    market_cutoff_ist: str = "15:30",
    strict_coarse_shift: bool = True,
) -> tuple[str | None, str]:
    """
    Map an IST publication timestamp to the earliest valid event trading day D0.

    Look-ahead rules:
    1. Non-trading days (weekends/NSE holidays) -> next NSE trading day.
    2. Published at or after market_cutoff_ist (default 15:30 IST) -> next NSE trading day.
    3. Coarse historical timestamp (e.g. date/hour-bucketed RSS) when strict_coarse_shift=True
       -> shifted strictly to the next trading day after publication date.
    4. Pre-open (< 09:15 IST) on a trading day -> same trading day ('pre_open').
    5. Intraday (09:15 <= t < cutoff) with exact timestamp -> same trading day ('intraday_cutoff').
    """
    dt = datetime.fromisoformat(published_at_ist)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    else:
        dt = dt.astimezone(IST)

    pub_date = dt.strftime("%Y-%m-%d")
    pub_time = dt.time()
    cutoff = parse_cutoff_time(market_cutoff_ist)

    if not calendar.is_trading_day(pub_date):
        return calendar.next_trading_day(pub_date, strictly_after=True), "holiday_next_session"

    if pub_time >= cutoff:
        return calendar.next_trading_day(pub_date, strictly_after=True), "post_close_next_session"

    if timestamp_precision == "coarse" and strict_coarse_shift:
        return calendar.next_trading_day(pub_date, strictly_after=True), "coarse_next_session"

    if pub_time < NSE_OPEN_TIME:
        return pub_date, "pre_open"

    return pub_date, "intraday_cutoff"
