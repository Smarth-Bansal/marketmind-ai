"""Event extraction orchestration pipeline: deduplicate -> cache lookup -> Gemini classify -> store."""

from __future__ import annotations

import sqlite3
from typing import Protocol

from app.adapters.base import utc_now_iso
from app.config import Settings, get_settings
from app.extraction.deduplicator import deduplicate_raw_items
from app.schemas.events import ExtractedEventLLM, ExtractionInput
from app.watchlist import WATCHLIST_BY_TICKER


class EventClassifier(Protocol):
    def classify_event(self, item: ExtractionInput) -> ExtractedEventLLM: ...


def run_extraction_pipeline(
    conn: sqlite3.Connection,
    classifier: EventClassifier,
    settings: Settings | None = None,
    limit: int = 50,
    run_dedup: bool = True,
) -> dict[str, int]:
    """Deduplicate raw_items and classify uncached canonical items via Gemini."""
    cfg = settings or get_settings()
    dedup_stats = deduplicate_raw_items(conn) if run_dedup else {}

    pending = conn.execute(
        """
        SELECT r.id, r.ticker, r.source_name, r.title, r.summary, r.url, r.published_at_ist
        FROM raw_items r
        LEFT JOIN extracted_events e
            ON e.raw_item_id = r.id
            AND e.model_name = ?
            AND e.prompt_version = ?
        WHERE r.is_canonical = 1
          AND r.ticker IS NOT NULL
          AND e.id IS NULL
        ORDER BY r.published_at_ist DESC, r.id ASC
        LIMIT ?
        """,
        (cfg.gemini_model, cfg.prompt_version, limit),
    ).fetchall()

    extracted = 0
    relevant = 0
    failed = 0

    for row in pending:
        stock = WATCHLIST_BY_TICKER.get(row["ticker"])
        inp = ExtractionInput(
            raw_item_id=row["id"],
            ticker_hint=row["ticker"],
            company_hint=stock.company_name if stock else None,
            source_name=row["source_name"],
            published_at_ist=row["published_at_ist"],
            title=row["title"],
            summary=row["summary"],
        )
        try:
            res = classifier.classify_event(inp)
        except Exception:
            failed += 1
            continue

        conn.execute(
            """
            INSERT INTO extracted_events (
                raw_item_id, is_relevant_corporate_event, company, ticker,
                event_type, direction, sentiment_label, sentiment_score,
                confidence, key_catalyst, source_link, published_at_ist,
                model_name, prompt_version, extracted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(raw_item_id) DO UPDATE SET
                is_relevant_corporate_event = excluded.is_relevant_corporate_event,
                company = excluded.company,
                ticker = excluded.ticker,
                event_type = excluded.event_type,
                direction = excluded.direction,
                sentiment_label = excluded.sentiment_label,
                sentiment_score = excluded.sentiment_score,
                confidence = excluded.confidence,
                key_catalyst = excluded.key_catalyst,
                model_name = excluded.model_name,
                prompt_version = excluded.prompt_version,
                extracted_at = excluded.extracted_at
            """,
            (
                row["id"],
                1 if res.is_relevant_corporate_event else 0,
                res.company,
                res.ticker,
                res.event_type,
                res.direction,
                res.sentiment_label,
                res.sentiment_score,
                res.confidence,
                res.key_catalyst,
                row["url"],
                row["published_at_ist"],
                cfg.gemini_model,
                cfg.prompt_version,
                utc_now_iso(),
            ),
        )
        conn.commit()
        extracted += 1
        if res.is_relevant_corporate_event:
            relevant += 1

    return {
        **dedup_stats,
        "pending_selected": len(pending),
        "extracted": extracted,
        "relevant_events": relevant,
        "failed": failed,
    }
