"""Yahoo Finance daily OHLCV adapter (.NS equities + ^NSEI Nifty 50 benchmark)."""

from __future__ import annotations

import math
import os
from pathlib import Path

import pandas as pd
import yfinance as yf

from app.adapters.base import MarketDataAdapter, RawResponseCache, utc_now_iso
from app.config import BACKEND_DIR
from app.schemas.data import DataSourceLimitInfo, PriceBarSchema


class YFinanceAdapter(MarketDataAdapter):
    """Fetches daily OHLCV + Adjusted Close from Yahoo Finance and caches raw JSON."""

    adapter_name = "yfinance"

    def __init__(self, cache: RawResponseCache | None = None) -> None:
        self.cache = cache
        # Keep yfinance tz/cookie cache inside project directory instead of ~/Library/Caches
        tz_dir = Path(os.environ.get("YFINANCE_TZ_CACHE_DIR", str(BACKEND_DIR / "data" / "cache" / "py-yfinance")))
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
