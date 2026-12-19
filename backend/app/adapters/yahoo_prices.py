"""Yahoo Finance daily OHLCV adapter (.NS equities + ^NSEI Nifty 50 benchmark)."""

from __future__ import annotations

from datetime import datetime, time
import math
import os
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from app.adapters.base import MarketDataAdapter, RawResponseCache, utc_now_iso
from app.config import BACKEND_DIR
from app.schemas.data import DataSourceLimitInfo, PriceBarSchema

IST = ZoneInfo("Asia/Kolkata")


def get_nse_market_session(now_ist: datetime | None = None) -> tuple[str, bool]:
    """Return human-readable NSE session label and whether regular market is open."""
    dt = now_ist.astimezone(IST) if now_ist else datetime.now(IST)
    if dt.weekday() >= 5:
        return "CLOSED (Weekend)", False
    t = dt.time()
    if time(9, 0) <= t < time(9, 15):
        return "PRE-OPEN", False
    if time(9, 15) <= t <= time(15, 30):
        return "OPEN (NSE Live)", True
    return "CLOSED (Last Session)", False


class YFinanceAdapter(MarketDataAdapter):
    """Fetches daily OHLCV + Adjusted Close from Yahoo Finance and caches raw JSON."""

    adapter_name = "yfinance"

    def __init__(self, cache: RawResponseCache | None = None) -> None:
        self.cache = cache
        # Keep yfinance tz/cookie cache inside project directory instead of ~/Library/Caches
        default_tz = "/tmp/marketmind/py-yfinance" if os.environ.get("VERCEL") else str(BACKEND_DIR / "data" / "cache" / "py-yfinance")
        tz_dir = Path(os.environ.get("YFINANCE_TZ_CACHE_DIR", default_tz))
        tz_dir.mkdir(parents=True, exist_ok=True)
        try:
            yf.set_tz_cache_location(str(tz_dir))
        except Exception:
            pass

    def fetch_daily_prices(
        self,
        symbols: dict[str, str],
        start_date: str,
        end_date: str,
    ) -> list[PriceBarSchema]:
        bars: list[PriceBarSchema] = []
        fetched_at = utc_now_iso()

        for ticker, yahoo_sym in symbols.items():
            hist = yf.Ticker(yahoo_sym).history(
                start=start_date,
                end=end_date,
                interval="1d",
                auto_adjust=False,
            )
            if hist is None or hist.empty:
                continue

            # Normalize index to YYYY-MM-DD string
            df = hist.copy()
            idx = pd.to_datetime(df.index)
            if idx.tz is not None:
                idx = idx.tz_convert("Asia/Kolkata").tz_localize(None)
            df.index = idx.strftime("%Y-%m-%d")

            if self.cache is not None:
                raw_payload = df.reset_index().rename(columns={"index": "Date"}).to_json(orient="records")
                self.cache.save(
                    self.adapter_name,
                    {"ticker": ticker, "symbol": yahoo_sym, "start": start_date, "end": end_date},
                    raw_payload,
                    ext="json",
                    http_status=200,
                )

            for dt_str, row in df.iterrows():
                close_val = float(row.get("Close", math.nan))
                adj_val = float(row.get("Adj Close", close_val))
                open_val = float(row.get("Open", math.nan))
                high_val = float(row.get("High", math.nan))
                low_val = float(row.get("Low", math.nan))
                vol_val = float(row.get("Volume", 0.0) or 0.0)
                if any(math.isnan(x) for x in (open_val, high_val, low_val, close_val, adj_val)):
                    continue
                bars.append(
                    PriceBarSchema(
                        ticker=ticker,
                        date=str(dt_str),
                        open=open_val,
                        high=high_val,
                        low=low_val,
                        close=close_val,
                        adj_close=adj_val,
                        volume=vol_val,
                        source=self.adapter_name,
                        fetched_at=fetched_at,
                    )
                )
        return bars

    def fetch_live_quotes(self, symbols: dict[str, str]) -> dict[str, dict[str, Any]]:
        """Fetch latest intraday/session quotes via a single batched yf.download call."""
        if not symbols:
            return {}
        yahoo_list = list(symbols.values())
        raw = yf.download(
            yahoo_list,
            period="5d",
            interval="1d",
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=True,
        )
        if raw is None or raw.empty:
            return {}

        fetched_at_ist = datetime.now(IST).isoformat(timespec="seconds")
        quotes: dict[str, dict[str, Any]] = {}
        multi = isinstance(raw.columns, pd.MultiIndex)

        for ticker, yahoo_sym in symbols.items():
            try:
                if multi:
                    if yahoo_sym not in raw.columns.get_level_values(0):
                        continue
                    sub = raw[yahoo_sym].dropna(subset=["Close"])
                else:
                    sub = raw.dropna(subset=["Close"])
                if sub.empty:
                    continue

                idx = pd.to_datetime(sub.index)
                if idx.tz is not None:
                    idx = idx.tz_convert("Asia/Kolkata").tz_localize(None)
                sub = sub.copy()
                sub.index = idx.strftime("%Y-%m-%d")

                last_date = str(sub.index[-1])
                last_row = sub.iloc[-1]
                live_price = float(last_row["Close"])
                if math.isnan(live_price) or live_price <= 0:
                    continue

                prev_close: float | None = None
                if len(sub) >= 2:
                    pc = float(sub.iloc[-2]["Close"])
                    if not math.isnan(pc) and pc > 0:
                        prev_close = pc

                live_change_pct = ((live_price / prev_close) - 1.0) if prev_close else None
                vol_raw = last_row.get("Volume", 0.0)
                live_volume = 0.0 if pd.isna(vol_raw) else float(vol_raw)
                high_raw = last_row.get("High")
                low_raw = last_row.get("Low")
                day_high = None if (high_raw is None or pd.isna(high_raw)) else float(high_raw)
                day_low = None if (low_raw is None or pd.isna(low_raw)) else float(low_raw)

                quotes[ticker] = {
                    "ticker": ticker,
                    "live_price": live_price,
                    "prev_close": prev_close,
                    "live_change_pct": live_change_pct,
                    "live_volume": live_volume,
                    "day_high": day_high,
                    "day_low": day_low,
                    "quote_date": last_date,
                    "fetched_at_ist": fetched_at_ist,
                }
            except Exception:
                continue

        return quotes

    def source_info(self) -> DataSourceLimitInfo:
        return DataSourceLimitInfo(
            adapter_name=self.adapter_name,
            domain="prices",
            status="active",
            permits_research_use=True,
            limits=[
                "Unofficial Yahoo Finance endpoint via yfinance; personal/research use only.",
                "Subject to rate-limiting under burst queries; raw responses are cached locally.",
                "Corporate-action adjustments rely on Yahoo Adj Close and should be cross-checked for anomalies.",
            ],
        )
