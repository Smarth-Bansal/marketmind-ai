"""Google News RSS adapter supporting live feeds and bounded historical date windows."""

from __future__ import annotations

import time
import urllib.parse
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
from app.watchlist import WATCHLIST, WatchlistStock

EVENT_KEYWORDS_QUERY = "(earnings OR results OR profit OR acquisition OR merger OR SEBI OR RBI OR order OR CEO OR dividend OR guidance)"


class GoogleNewsRssAdapter(NewsFilingsAdapter):
    """Fetches Indian equity news headlines from Google News RSS (en-IN)."""

    adapter_name = "google_news_rss"

    def __init__(
        self,
        cache: RawResponseCache | None = None,
        stocks: tuple[WatchlistStock, ...] = WATCHLIST,
        date_windows: list[tuple[str, str]] | None = None,
        request_delay_sec: float = 0.25,
        timeout: float = 12.0,
    ) -> None:
        self.cache = cache
        self.stocks = stocks
        self.date_windows = date_windows  # Optional [(after_yyyy_mm_dd, before_yyyy_mm_dd), ...]
        self.request_delay_sec = request_delay_sec
        self.timeout = timeout

    @staticmethod
    def _build_query(stock: WatchlistStock, after: str | None = None, before: str | None = None) -> str:
        short_name = stock.company_name.replace(" Limited", "").replace(" India", "")
        base = f'"{short_name}" {EVENT_KEYWORDS_QUERY}'
        if after and before:
            return f"{base} after:{after} before:{before}"
        return base

    @staticmethod
    def _clean_title_and_source(raw_title: str, source_tag: str) -> tuple[str, str]:
        source = (source_tag or "Google News").strip()
        title = strip_html(raw_title)
        suffix = f" - {source}"
        if title.endswith(suffix):
            title = title[: -len(suffix)].strip()
        return title, source

    def fetch_items(self) -> list[RawNewsItemSchema]:
        items: list[RawNewsItemSchema] = []
        ingested_at = utc_now_iso()
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) MarketMindResearch/1.0"}
        windows: list[tuple[str | None, str | None]] = (
            [(a, b) for a, b in self.date_windows] if self.date_windows else [(None, None)]
        )

        with httpx.Client(timeout=self.timeout, headers=headers, follow_redirects=True) as client:
            for stock in self.stocks:
                for after, before in windows:
                    q = self._build_query(stock, after=after, before=before)
                    encoded_q = urllib.parse.quote_plus(q)
                    url = f"https://news.google.com/rss/search?q={encoded_q}&hl=en-IN&gl=IN&ceid=IN:en"
                    try:
                        resp = client.get(url)
                        resp.raise_for_status()
                    except Exception:
                        continue

                    cache_key = "uncached"
                    if self.cache is not None:
                        cache_key, _ = self.cache.save(
                            self.adapter_name,
                            {"ticker": stock.ticker, "after": after, "before": before},
                            resp.content,
                            ext="xml",
                            http_status=resp.status_code,
                        )

                    try:
                        root = ET.fromstring(resp.content)
                    except ET.ParseError:
                        continue

                    for node in root.findall("./channel/item"):
                        raw_title = node.findtext("title") or ""
                        source_el = node.find("source")
                        source_tag = source_el.text if source_el is not None and source_el.text else ""
                        title, source_name = self._clean_title_and_source(raw_title, source_tag)
                        link = (node.findtext("link") or "").strip()
                        pub_raw = node.findtext("pubDate") or ""
                        if not title or not pub_raw:
                            continue
                        try:
                            utc_str, ist_str, precision = parse_rfc2822_timestamp(pub_raw)
                        except Exception:
                            continue
                        items.append(
                            RawNewsItemSchema(
                                dedup_hash=make_dedup_hash(stock.ticker, title, link),
                                source_adapter=self.adapter_name,
                                source_name=source_name,
                                ticker=stock.ticker,
                                title=title[:300],
                                summary="",
                                url=link,
                                published_at_utc=utc_str,
                                published_at_ist=ist_str,
                                timestamp_precision=precision,
                                raw_cache_key=cache_key,
                                ingested_at=ingested_at,
                            )
                        )
                    if self.request_delay_sec > 0:
                        time.sleep(self.request_delay_sec)
        return items

    def source_info(self) -> DataSourceLimitInfo:
        return DataSourceLimitInfo(
            adapter_name=self.adapter_name,
            domain="news",
            status="active",
            permits_research_use=True,
            limits=[
                "Capped at ~100 headlines per RSS query; returns headline, publisher, and link only (no article body).",
                "Older historical entries may have coarse hour-level timestamps; strict alignment shifts coarse items to next session.",
                "Google Terms require preserving attribution and outbound publisher links.",
            ],
        )
