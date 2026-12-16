"""Cross-source deduplication and SEO noise filtering for raw news and filings."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime
from difflib import SequenceMatcher

# Filter out generic SEO live-price pages before calling Gemini
NOISE_TITLE_PATTERNS = (
    re.compile(r"share price\s*[-:|]\s*live", re.IGNORECASE),
    re.compile(r"stock price today\s*[-:|]", re.IGNORECASE),
    re.compile(r"live stock price", re.IGNORECASE),
    re.compile(r"share price today\s*live", re.IGNORECASE),
    re.compile(r"stock quote and charts", re.IGNORECASE),
)

SOURCE_PRIORITY = {
    "nse_rss": 0,
    "indian_financial_rss": 1,
    "google_news_rss": 2,
    "demo_replay": 3,
}


def is_noise_headline(title: str) -> bool:
    """Return True for non-event generic price-ticker pages."""
    t = (title or "").strip()
    if len(t) < 12:
        return True
    return any(pat.search(t) for pat in NOISE_TITLE_PATTERNS)


def normalize_title_tokens(title: str) -> set[str]:
    """Normalize headline into meaningful lowercase tokens for similarity checks."""
    stopwords = {"the", "a", "an", "in", "on", "at", "for", "of", "to", "and", "or", "with", "by", "as", "is", "are", "ltd", "limited", "india"}
    tokens = set(re.findall(r"[a-z0-9]+", (title or "").lower()))
    return {tok for tok in tokens if len(tok) > 1 and tok not in stopwords}


def title_similarity(title_a: str, title_b: str) -> float:
    """Combined token Jaccard and sequence similarity for near-duplicate detection."""
    ta = normalize_title_tokens(title_a)
    tb = normalize_title_tokens(title_b)
    if not ta or not tb:
        return 0.0
    jaccard = len(ta & tb) / len(ta | tb)
    seq = SequenceMatcher(None, title_a.lower(), title_b.lower()).ratio()
    return max(jaccard, seq)


def deduplicate_raw_items(
    conn: sqlite3.Connection,
    similarity_threshold: float = 0.72,
    window_hours: float = 24.0,
) -> dict[str, int]:
    """Cluster duplicate stories per ticker within +/- window_hours and pick one canonical item."""
    rows = conn.execute(
        """
        SELECT id, ticker, source_adapter, title, published_at_ist
        FROM raw_items
        WHERE ticker IS NOT NULL
        ORDER BY ticker ASC, published_at_ist ASC, id ASC
        """
    ).fetchall()

    clusters: list[dict] = []
    current_ticker: str | None = None
    ticker_clusters: list[dict] = []

    for row in rows:
        ticker = row["ticker"]
        if ticker != current_ticker:
            clusters.extend(ticker_clusters)
            ticker_clusters = []
            current_ticker = ticker

        dt = datetime.fromisoformat(row["published_at_ist"])
        title = row["title"]
        matched_cluster = None
        for cl in reversed(ticker_clusters):
            rep_dt = cl["rep_dt"]
            if abs((dt - rep_dt).total_seconds()) / 3600.0 > window_hours:
                # Rows are sorted chronologically; older clusters won't match
                break
            if title_similarity(title, cl["rep_title"]) >= similarity_threshold:
                matched_cluster = cl
                break

        item_entry = {
            "id": row["id"],
            "source_adapter": row["source_adapter"],
            "dt": dt,
            "title": title,
            "is_noise": is_noise_headline(title),
        }
        if matched_cluster is None:
            ticker_clusters.append(
                {
                    "ticker": ticker,
                    "rep_dt": dt,
                    "rep_title": title,
                    "items": [item_entry],
                }
            )
        else:
            matched_cluster["items"].append(item_entry)

    clusters.extend(ticker_clusters)

    canonical_count = 0
    duplicate_count = 0
    noise_count = 0

    for cl in clusters:
        items = cl["items"]
        cluster_seed = f"{cl['ticker']}|{cl['rep_dt'].isoformat()}|{cl['rep_title'][:80]}"
        cluster_id = hashlib.sha256(cluster_seed.encode("utf-8")).hexdigest()[:16]

        # Prefer non-noise, highest-priority source adapter, then earliest timestamp
        items_sorted = sorted(
            items,
            key=lambda x: (
                1 if x["is_noise"] else 0,
                SOURCE_PRIORITY.get(x["source_adapter"], 99),
                x["dt"],
                x["id"],
            ),
        )
        canonical_id = items_sorted[0]["id"]
        for item in items_sorted:
            if item["is_noise"]:
                is_can = 0
                noise_count += 1
            elif item["id"] == canonical_id:
                is_can = 1
                canonical_count += 1
            else:
                is_can = 0
                duplicate_count += 1

            conn.execute(
                "UPDATE raw_items SET dedup_cluster_id = ?, is_canonical = ? WHERE id = ?",
                (cluster_id, is_can, item["id"]),
            )

    conn.commit()
    return {
        "total_items": len(rows),
        "clusters": len(clusters),
        "canonical_non_noise": canonical_count,
        "duplicates_suppressed": duplicate_count,
        "noise_filtered": noise_count,
    }
