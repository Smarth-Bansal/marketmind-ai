"""Indian financial media RSS adapter (Economic Times, Livemint, Moneycontrol)."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import httpx

from app.adapters.base import (
    NewsFilingsAdapter,
    RawResponseCache,
    make_dedup_hash,
    parse_rfc2822_timestamp,
    strip_html,
    utc_now_iso,
)
from app.schemas.data import DataSourceLimitInfo, RawNewsItemSchema
from app.watchlist import match_watchlist_ticker

FINANCIAL_RSS_FEEDS: dict[str, str] = {
    "Economic Times Markets": "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
    "Livemint Markets": "https://www.livemint.com/rss/markets",
    "Moneycontrol Top News": "https://www.moneycontrol.com/rss/MCtopnews.xml",
}


class IndianFinancialRssAdapter(NewsFilingsAdapter):
    """Fetches public Indian financial news RSS feeds and filters to watchlist stocks."""

    adapter_name = "indian_financial_rss"

    def __init__(self, cache: RawResponseCache | None = None, timeout: float = 12.0) -> None:
        self.cache = cache
        self.timeout = timeout

    def fetch_items(self) -> list[RawNewsItemSchema]:
        items: list[RawNewsItemSchema] = []
        ingested_at = utc_now_iso()
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) MarketMindResearch/1.0"}

        with httpx.Client(timeout=self.timeout, headers=headers, follow_redirects=True) as client:
            for source_name, url in FINANCIAL_RSS_FEEDS.items():
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                except Exception:
                    continue

                cache_key = "uncached"
                if self.cache is not None:
                    cache_key, _ = self.cache.save(
                        self.adapter_name,
                        {"source": source_name, "url": url},
                        resp.content,
                        ext="xml",
                        http_status=resp.status_code,
                    )

                try:
                    root = ET.fromstring(resp.content)
                except ET.ParseError:
                    continue

                for node in root.findall("./channel/item"):
                    title = strip_html(node.findtext("title") or "")
                    desc = strip_html(node.findtext("description") or "")
                    link = (node.findtext("link") or "").strip()
                    pub_raw = node.findtext("pubDate") or ""
                    if not title or not pub_raw:
                        continue
                    ticker = match_watchlist_ticker(title) or match_watchlist_ticker(desc)
                    if not ticker:
                        continue
                    try:
                        utc_str, ist_str, precision = parse_rfc2822_timestamp(pub_raw)
                    except Exception:
                        continue

                    items.append(
                        RawNewsItemSchema(
                            dedup_hash=make_dedup_hash(ticker, title, link),
                            source_adapter=self.adapter_name,
                            source_name=source_name,
                            ticker=ticker,
                            title=title[:300],
                            summary=desc[:1000],
                            url=link,
                            published_at_utc=utc_str,
                            published_at_ist=ist_str,
                            timestamp_precision=precision,
                            raw_cache_key=cache_key,
                            ingested_at=ingested_at,
                        )
                    )
        return items

    def source_info(self) -> DataSourceLimitInfo:
        return DataSourceLimitInfo(
            adapter_name=self.adapter_name,
            domain="news",
            status="active",
            permits_research_use=True,
            limits=[
                "Rolling latest headlines only (no historical archive via RSS).",
                "Metadata/headline only; full article scraping is avoided per publisher copyright.",
            ],
        )
