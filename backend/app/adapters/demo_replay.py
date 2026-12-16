"""Demo replay adapter reading committed cached real market & news snapshots."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from app.adapters.base import MarketDataAdapter, NewsFilingsAdapter
from app.schemas.data import DataSourceLimitInfo, PriceBarSchema, RawNewsItemSchema


class DemoReplayMarketAdapter(MarketDataAdapter):
    """Replays real historical prices from a committed Parquet snapshot."""

    adapter_name = "demo_replay"

    def __init__(self, snapshot_dir: Path) -> None:
        self.snapshot_dir = snapshot_dir

    def fetch_daily_prices(
        self,
        symbols: dict[str, str],
        start_date: str,
        end_date: str,
    ) -> list[PriceBarSchema]:
        pq = self.snapshot_dir / "prices.parquet"
        if not pq.exists():
            return []
        df = pd.read_parquet(pq)
        df = df[df["ticker"].isin(symbols.keys())]
        df = df[(df["date"] >= start_date) & (df["date"] <= end_date)]
        return [PriceBarSchema(**rec) for rec in df.to_dict(orient="records")]

    def source_info(self) -> DataSourceLimitInfo:
        return DataSourceLimitInfo(
            adapter_name=self.adapter_name,
            domain="demo",
            status="demo",
            permits_research_use=True,
            limits=[
                "DEMO MODE: Replays cached real historical market data without live network calls.",
            ],
        )


class DemoReplayNewsAdapter(NewsFilingsAdapter):
    """Replays real cached filings and headlines from JSON snapshot."""

    adapter_name = "demo_replay"

    def __init__(self, snapshot_dir: Path) -> None:
        self.snapshot_dir = snapshot_dir

    def fetch_items(self) -> list[RawNewsItemSchema]:
        json_path = self.snapshot_dir / "raw_items.json"
        if not json_path.exists():
            return []
        data = json.loads(json_path.read_text(encoding="utf-8"))
        return [RawNewsItemSchema(**item) for item in data]

    def source_info(self) -> DataSourceLimitInfo:
        return DataSourceLimitInfo(
            adapter_name=self.adapter_name,
            domain="demo",
            status="demo",
            permits_research_use=True,
            limits=[
                "DEMO MODE: Replays cached real historical filings and headlines.",
            ],
        )
