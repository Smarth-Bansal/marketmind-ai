"""Unit tests for event extraction, schema validation, deduplication, caching, and look-ahead isolation."""

from __future__ import annotations

import json
from pathlib import Path

from app.adapters.base import make_dedup_hash
from app.config import Settings
from app.db import get_connection, init_db, upsert_raw_items
from app.extraction.deduplicator import deduplicate_raw_items, is_noise_headline
from app.extraction.gemini_client import build_batch_extraction_prompt, build_extraction_prompt
from app.extraction.pipeline import run_extraction_pipeline
from app.schemas.data import RawNewsItemSchema
from app.schemas.events import ExtractedEventLLM, ExtractionInput


class StubClassifier:
    """Deterministic test double for Gemini classification."""

    def __init__(self) -> None:
        self.calls: list[ExtractionInput] = []

    def classify_event(self, item: ExtractionInput) -> ExtractedEventLLM:
        self.calls.append(item)
        return ExtractedEventLLM(
            is_relevant_corporate_event=True,
            company="Reliance Industries Limited",
            ticker=item.ticker_hint or "RELIANCE",
            event_type="earnings",
            direction="positive",
            sentiment_label="bullish",
            sentiment_score=0.75,
            confidence=0.88,
            key_catalyst="Q3 profit rose 12% YoY on retail and telecom growth.",
        )


def test_extraction_prompt_excludes_price_and_volume_fields() -> None:
    inp = ExtractionInput(
        raw_item_id=1,
        ticker_hint="RELIANCE",
        company_hint="Reliance Industries Limited",
        source_name="NSE Announcements",
        published_at_ist="2026-10-15T16:10:00+05:30",
        title="Reliance Industries reports Q2 FY27 consolidated net profit up 12% YoY",
        summary="Board approved quarterly results.",
    )
    prompt = build_extraction_prompt(inp)
    for forbidden in ("adj_close", "volume", "abn_vol", "abnormal_return", "car_"):
        assert forbidden not in prompt.lower()
    assert "Reliance Industries reports Q2 FY27" in prompt


def test_noise_filter_and_cross_source_deduplication(tmp_path: Path) -> None:
    db_file = tmp_path / "test.db"
    settings = Settings(database_path=str(db_file), gemini_model="test-model", prompt_version="v1")
    init_db(settings, db_path=db_file)
    conn = get_connection(db_file)

    assert is_noise_headline("Reliance Industries Share Price - Live NSE")
    assert not is_noise_headline("Reliance Industries Q3 net profit jumps 15% YoY")

    items = [
        RawNewsItemSchema(
            dedup_hash=make_dedup_hash("RELIANCE", "Reliance Industries Q3 profit rises 15%", "https://example.com/1"),
            source_adapter="google_news_rss",
            source_name="Mint",
            ticker="RELIANCE",
            title="Reliance Industries Q3 profit rises 15% YoY",
            summary="",
            url="https://example.com/1",
            published_at_utc="2026-01-16T10:00:00Z",
            published_at_ist="2026-01-16T15:30:00+05:30",
            timestamp_precision="exact",
            raw_cache_key="k1",
            ingested_at="2026-01-16T10:05:00Z",
        ),
        RawNewsItemSchema(
            dedup_hash=make_dedup_hash("RELIANCE", "RELIANCE: Reliance Industries Q3 profit rises 15% YoY", ""),
            source_adapter="nse_rss",
            source_name="NSE Announcements",
            ticker="RELIANCE",
            title="Reliance Industries Q3 profit rises 15% YoY on strong retail",
            summary="Financial results submitted.",
            url="",
            published_at_utc="2026-01-16T10:15:00Z",
            published_at_ist="2026-01-16T15:45:00+05:30",
            timestamp_precision="exact",
            raw_cache_key="k2",
            ingested_at="2026-01-16T10:20:00Z",
        ),
        RawNewsItemSchema(
            dedup_hash=make_dedup_hash("RELIANCE", "Reliance Industries Share Price - Live NSE", "https://example.com/seo"),
            source_adapter="google_news_rss",
            source_name="SEO Site",
            ticker="RELIANCE",
            title="Reliance Industries Share Price - Live NSE",
            summary="",
            url="https://example.com/seo",
            published_at_utc="2026-01-16T11:00:00Z",
            published_at_ist="2026-01-16T16:30:00+05:30",
            timestamp_precision="exact",
            raw_cache_key="k3",
            ingested_at="2026-01-16T11:05:00Z",
        ),
    ]
    upsert_raw_items(conn, items)

    stats = deduplicate_raw_items(conn)
    assert stats["noise_filtered"] == 1
    assert stats["duplicates_suppressed"] == 1
    assert stats["canonical_non_noise"] == 1

    # Canonical item should be NSE RSS over Google News
    stub = StubClassifier()
    run1 = run_extraction_pipeline(conn, classifier=stub, settings=settings, limit=10)
    assert run1["extracted"] == 1
    assert len(stub.calls) == 1
    assert stub.calls[0].source_name == "NSE Announcements"

    # Second run must hit extraction cache and invoke classifier 0 times
    run2 = run_extraction_pipeline(conn, classifier=stub, settings=settings, limit=10)
    assert run2["extracted"] == 0
    assert len(stub.calls) == 1
    conn.close()


class BatchStubClassifier(StubClassifier):
    """Deterministic batch test double verifying batch classification."""

    def __init__(self) -> None:
        super().__init__()
        self.batch_calls: list[list[ExtractionInput]] = []

    def classify_events_batch(self, items: list[ExtractionInput]) -> dict[int, ExtractedEventLLM]:
        self.batch_calls.append(items)
        return {
            it.raw_item_id: ExtractedEventLLM(
                is_relevant_corporate_event=True,
                company="Reliance Industries Limited",
                ticker=it.ticker_hint or "RELIANCE",
                event_type="earnings",
                direction="positive",
                sentiment_label="bullish",
                sentiment_score=0.7,
                confidence=0.85,
                key_catalyst=f"Catalyst for {it.title[:40]}",
            )
            for it in items
        }


def test_batch_extraction_prompt_and_pipeline(tmp_path: Path) -> None:
    sample_inputs = [
        ExtractionInput(
            raw_item_id=i,
            ticker_hint="RELIANCE",
            company_hint="Reliance Industries Limited",
            source_name="NSE Announcements",
            published_at_ist=f"2026-02-0{i}T10:00:00+05:30",
            title=f"Reliance Industries Q{i} results update",
            summary="Board approved results.",
        )
        for i in range(1, 3)
    ]
    prompt = build_batch_extraction_prompt(sample_inputs)
    for forbidden in ("adj_close", "volume", "abn_vol", "abnormal_return", "car_"):
        assert forbidden not in prompt.lower()
    assert '"raw_item_id": 1' in prompt and '"raw_item_id": 2' in prompt

    db_file = tmp_path / "batch.db"
    settings = Settings(database_path=str(db_file), gemini_model="test-model", prompt_version="v1")
    init_db(settings, db_path=db_file)
    conn = get_connection(db_file)
    titles = [
        "Reliance Industries approves Q3 standalone financial results",
        "Reliance Retail acquires regional grocery supply chain network",
        "Jio expands 5G enterprise fiber rollout across 12 Indian cities",
        "Reliance O2C refinery completes scheduled maintenance turnaround",
        "Reliance appoints new independent director to corporate board",
    ]
    items = [
        RawNewsItemSchema(
            dedup_hash=make_dedup_hash("RELIANCE", titles[i - 1], f"https://example.com/{i}"),
            source_adapter="nse_rss",
            source_name="NSE Announcements",
            ticker="RELIANCE",
            title=titles[i - 1],
            summary="Corporate filing.",
            url=f"https://example.com/{i}",
            published_at_utc=f"2026-02-{i * 4:02d}T04:00:00Z",
            published_at_ist=f"2026-02-{i * 4:02d}T09:30:00+05:30",
            timestamp_precision="exact",
            raw_cache_key=f"bk{i}",
            ingested_at="2026-02-25T00:00:00Z",
        )
        for i in range(1, 6)
    ]
    upsert_raw_items(conn, items)

    stub = BatchStubClassifier()
    stats = run_extraction_pipeline(conn, classifier=stub, settings=settings, limit=10, batch_size=10)
    assert stats["extracted"] == 5
    assert len(stub.batch_calls) == 1
    assert len(stub.batch_calls[0]) == 5

    # Cache check on second run
    stats2 = run_extraction_pipeline(conn, classifier=stub, settings=settings, limit=10, batch_size=10)
    assert stats2["extracted"] == 0
    assert len(stub.batch_calls) == 1
    conn.close()
