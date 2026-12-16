"""NSE India official corporate announcements RSS adapter."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime

import httpx

from app.adapters.base import (
    IST,
    NewsFilingsAdapter,
    RawResponseCache,
    make_dedup_hash,
    strip_html,
    to_utc_and_ist,
    utc_now_iso,
)
from app.schemas.data import DataSourceLimitInfo, RawNewsItemSchema
from app.watchlist import match_watchlist_ticker

NSE_FEEDS: dict[str, str] = {
    "NSE Announcements": "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
    "NSE Corporate Actions": "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml",
}


class NSERssFilingsAdapter(NewsFilingsAdapter):
    """Fetches NSE official corporate announcement RSS feeds and matches watchlist tickers."""

    adapter_name = "nse_rss"

    def __init__(self, cache: RawResponseCache | None = None, timeout: float = 15.0) -> None:
        self.cache = cache
        self.timeout = timeout

    def _parse_nse_pubdate(self, raw: str) -> tuple[str, str]:
        raw = (raw or "").strip()
        for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y"):
            try:
                dt = datetime.strptime(raw, fmt).replace(tzinfo=IST)
                return to_utc_and_ist(dt)
            except ValueError:
                continue
        now_ist = datetime.now(IST)
        return to_utc_and_ist(now_ist)

    def fetch_items(self) -> list[RawNewsItemSchema]:
        items: list[RawNewsItemSchema] = []
        ingested_at = utc_now_iso()
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) MarketMindResearch/1.0"}

        with httpx.Client(timeout=self.timeout, headers=headers, follow_redirects=True) as client:
            for source_label, url in NSE_FEEDS.items():
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                except Exception:
                    continue

                cache_key = "uncached"
                if self.cache is not None:
                    cache_key, _ = self.cache.save(
                        self.adapter_name,
                        {"feed": source_label, "url": url},
                        resp.content,
                        ext="xml",
                        http_status=resp.status_code,
                    )

                try:
                    root = ET.fromstring(resp.content)
                except ET.ParseError:
                    continue

                for node in root.findall("./channel/item"):
                    company_title = strip_html(node.findtext("title") or "")
                    desc = strip_html(node.findtext("description") or "")
                    link = (node.findtext("link") or "").strip()
                    pub_raw = node.findtext("pubDate") or ""

                    combined = f"{company_title} {desc}".strip()
                    ticker = match_watchlist_ticker(company_title) or match_watchlist_ticker(combined)
                    if not ticker:
                        continue

                    utc_str, ist_str = self._parse_nse_pubdate(pub_raw)
                    headline = f"{company_title}: {desc}" if desc else company_title
                    items.append(
                        RawNewsItemSchema(
                            dedup_hash=make_dedup_hash(ticker, headline, link),
                            source_adapter=self.adapter_name,
                            source_name=source_label,
                            ticker=ticker,
                            title=headline[:300],
                            summary=desc[:1000],
                            url=link,
                            published_at_utc=utc_str,
                            published_at_ist=ist_str,
                            timestamp_precision="exact",
                            raw_cache_key=cache_key,
                            ingested_at=ingested_at,
                        )
                    )
        return items

    def source_info(self) -> DataSourceLimitInfo:
        return DataSourceLimitInfo(
            adapter_name=self.adapter_name,
            domain="filings",
            status="active",
            permits_research_use=True,
            limits=[
                "Rolling recent window only (~1,200 recent filings; no multi-year archive via RSS).",
                "Some RSS items omit direct attachment PDF links (<link> is empty).",
                "NSE Terms prohibit commercial redistribution; cloud IPs may face rate limits.",
            ],
        )
