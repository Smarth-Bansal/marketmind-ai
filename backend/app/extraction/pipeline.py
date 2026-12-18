"""Event extraction orchestration pipeline: deduplicate -> cache lookup -> Gemini classify -> store."""

from __future__ import annotations

import sqlite3
import time
from typing import Protocol

from app.adapters.base import utc_now_iso
from app.config import Settings, get_settings
from app.extraction.deduplicator import deduplicate_raw_items
from app.schemas.events import ExtractedEventLLM, ExtractionInput
from app.watchlist import WATCHLIST_BY_TICKER


class EventClassifier(Protocol):
    def classify_event(self, item: ExtractionInput) -> ExtractedEventLLM: ...


def _select_spread_rows(
    conn: sqlite3.Connection,
    model_name: str,
    prompt_version: str,
    limit: int,
) -> list[sqlite3.Row]:
    """Select uncached canonical items evenly spread across months (2025-01+), preferring distinct tickers per month."""
    if limit <= 0:
        return []
    candidates = conn.execute(
        """
        SELECT r.id, r.ticker, r.source_name, r.title, r.summary, r.url, r.published_at_ist
        FROM raw_items r
        LEFT JOIN extracted_events e
            ON e.raw_item_id = r.id
            AND e.model_name = ?
            AND e.prompt_version = ?
        WHERE r.is_canonical = 1
          AND r.ticker IS NOT NULL
          AND r.published_at_ist >= '2025-01-01'
          AND e.id IS NULL
        ORDER BY r.published_at_ist ASC, r.id ASC
        """,
        (model_name, prompt_version),
    ).fetchall()

    by_month: dict[str, list[sqlite3.Row]] = {}
    for row in candidates:
        month = row["published_at_ist"][:7]
        by_month.setdefault(month, []).append(row)

    selected: list[sqlite3.Row] = []
    seen_tickers_by_month: dict[str, set[str]] = {m: set() for m in by_month}
    months = list(by_month.keys())

    while len(selected) < limit and months:
        next_months: list[str] = []
        for m in months:
            if len(selected) >= limit:
                break
            bucket = by_month[m]
            if not bucket:
                continue
            seen = seen_tickers_by_month[m]
            pick_idx = next((i for i, r in enumerate(bucket) if r["ticker"] not in seen), 0)
            chosen = bucket.pop(pick_idx)
            seen.add(chosen["ticker"])
            selected.append(chosen)
            if bucket:
                next_months.append(m)
        months = next_months

    return selected


def _persist_extracted_event(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    res: ExtractedEventLLM,
    cfg: Settings,
) -> None:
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


def _row_to_input(row: sqlite3.Row) -> ExtractionInput:
    stock = WATCHLIST_BY_TICKER.get(row["ticker"])
    return ExtractionInput(
        raw_item_id=row["id"],
        ticker_hint=row["ticker"],
        company_hint=stock.company_name if stock else None,
        source_name=row["source_name"],
        published_at_ist=row["published_at_ist"],
        title=row["title"],
        summary=row["summary"],
    )


def run_extraction_pipeline(
    conn: sqlite3.Connection,
    classifier: EventClassifier,
    settings: Settings | None = None,
    limit: int = 50,
    run_dedup: bool = True,
    delay_sec: float = 0.0,
    sample_strategy: str = "recent",
    batch_size: int = 10,
) -> dict[str, int]:
    """Deduplicate raw_items and classify uncached canonical items via Gemini."""
    cfg = settings or get_settings()
    dedup_stats = deduplicate_raw_items(conn) if run_dedup else {}

    if sample_strategy == "spread":
        pending = _select_spread_rows(conn, cfg.gemini_model, cfg.prompt_version, limit)
    elif sample_strategy == "recent":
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
            (cfg.gemini_model, cfg.prompt_version, max(limit, 0)),
        ).fetchall()
    else:
        raise ValueError(f"Unsupported sample_strategy: {sample_strategy}")

    extracted = 0
    relevant = 0
    failed = 0

    use_batch = batch_size > 1 and callable(getattr(classifier, "classify_events_batch", None))
    if use_batch:
        for start in range(0, len(pending), batch_size):
            chunk = pending[start : start + batch_size]
            inputs = [_row_to_input(r) for r in chunk]
            try:
                batch_results = classifier.classify_events_batch(inputs)
            except Exception:
                failed += len(chunk)
                continue

            for row in chunk:
                res = batch_results.get(row["id"])
                if res is None:
                    failed += 1
                    continue
                _persist_extracted_event(conn, row, res, cfg)
                extracted += 1
                if res.is_relevant_corporate_event:
                    relevant += 1
            conn.commit()
            if delay_sec > 0 and start + batch_size < len(pending):
                time.sleep(delay_sec)
    else:
        for idx, row in enumerate(pending):
            inp = _row_to_input(row)
            try:
                res = classifier.classify_event(inp)
            except Exception:
                failed += 1
                continue

            _persist_extracted_event(conn, row, res, cfg)
            conn.commit()
            extracted += 1
            if res.is_relevant_corporate_event:
                relevant += 1
            if delay_sec > 0 and idx + 1 < len(pending):
                time.sleep(delay_sec)

    return {
        **dedup_stats,
        "pending_selected": len(pending),
        "extracted": extracted,
        "relevant_events": relevant,
        "failed": failed,
    }
