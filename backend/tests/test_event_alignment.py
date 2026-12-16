"""Unit tests for IST event timestamp alignment and market-close cutoff rules."""

from __future__ import annotations

from app.quant.calendar import NSETradingCalendar, align_event_to_trading_day


def _sample_calendar() -> NSETradingCalendar:
    # Mon 2026-01-05, Tue 2026-01-06, (Wed 2026-01-07 holiday), Thu 2026-01-08, Fri 2026-01-09, Mon 2026-01-12
    return NSETradingCalendar([
        "2026-01-05",
        "2026-01-06",
        "2026-01-08",
        "2026-01-09",
        "2026-01-12",
    ])


def test_pre_open_and_intraday_alignment() -> None:
    cal = _sample_calendar()
    d0, rule = align_event_to_trading_day("2026-01-05T08:45:00+05:30", cal)
    assert (d0, rule) == ("2026-01-05", "pre_open")

    d0, rule = align_event_to_trading_day("2026-01-05T11:30:00+05:30", cal)
    assert (d0, rule) == ("2026-01-05", "intraday_cutoff")


def test_post_close_shifts_to_next_trading_session() -> None:
    cal = _sample_calendar()
    # Exactly at 15:30 IST -> next session
    d0, rule = align_event_to_trading_day("2026-01-05T15:30:00+05:30", cal)
    assert (d0, rule) == ("2026-01-06", "post_close_next_session")

    # After 15:30 before a midweek NSE holiday (2026-01-07 skipped -> 2026-01-08)
    d0, rule = align_event_to_trading_day("2026-01-06T18:10:00+05:30", cal)
    assert (d0, rule) == ("2026-01-08", "post_close_next_session")


def test_weekend_and_holiday_shift_to_next_trading_day() -> None:
    cal = _sample_calendar()
    d0, rule = align_event_to_trading_day("2026-01-10T12:00:00+05:30", cal)  # Saturday
    assert (d0, rule) == ("2026-01-12", "holiday_next_session")

    d0, rule = align_event_to_trading_day("2026-01-07T10:00:00+05:30", cal)  # Holiday
    assert (d0, rule) == ("2026-01-08", "holiday_next_session")


def test_coarse_timestamp_shifts_next_session_when_strict() -> None:
    cal = _sample_calendar()
    d0, rule = align_event_to_trading_day(
        "2026-01-05T12:30:00+05:30",
        cal,
        timestamp_precision="coarse",
        strict_coarse_shift=True,
    )
    assert (d0, rule) == ("2026-01-06", "coarse_next_session")
