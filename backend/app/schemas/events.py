"""Pydantic schemas for Gemini structured event extraction and grounded explanations."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

EventType = Literal["earnings", "regulation", "m_and_a", "leadership", "sector", "non_material"]
EventDirection = Literal["positive", "negative", "neutral"]
SentimentLabel = Literal["bullish", "bearish", "neutral"]


class ExtractionInput(BaseModel):
    """Strictly text-only input passed to Gemini. Must NEVER contain price/volume/return data."""

    raw_item_id: int
    ticker_hint: str | None = None
    company_hint: str | None = None
    source_name: str
    published_at_ist: str
    title: str
    summary: str = ""


class ExtractedEventLLM(BaseModel):
    """Structured JSON schema enforced by google-genai response_schema."""

    is_relevant_corporate_event: bool = Field(
        description="True if this describes a material corporate, regulatory, earnings, M&A, leadership, or sector event; False for generic live share-price SEO pages or noise."
    )
    company: str = Field(description="Canonical company name.")
    ticker: str = Field(description="NSE symbol from watchlist (e.g. RELIANCE, TCS) or UNKNOWN.")
    event_type: EventType
    direction: EventDirection
    sentiment_label: SentimentLabel
    sentiment_score: float = Field(ge=-1.0, le=1.0, description="Text-only tone score from -1.0 (very negative) to +1.0 (very positive).")
    confidence: float = Field(ge=0.0, le=1.0, description="Classification confidence from 0.0 to 1.0 based strictly on headline/filing clarity.")
    key_catalyst: str = Field(max_length=240, description="One-sentence summary of the corporate catalyst stated in the text.")


class BatchExtractedEventItemLLM(ExtractedEventLLM):
    """Single item in a batched Gemini extraction response."""

    raw_item_id: int = Field(description="Exact raw_item_id from the input item.")


class BatchExtractedEventsLLM(BaseModel):
    """Structured JSON wrapper for batched Gemini event extraction."""

    items: list[BatchExtractedEventItemLLM]


class ExtractedEventRecord(BaseModel):
    """Persisted event record combining LLM classification with metadata and aligned trading date."""

    id: int | None = None
    raw_item_id: int
    is_relevant_corporate_event: bool
    company: str
    ticker: str
    event_type: EventType
    direction: EventDirection
    sentiment_label: SentimentLabel
    sentiment_score: float
    confidence: float
    key_catalyst: str
    source_name: str = ""
    source_link: str = ""
    title: str = ""
    published_at_ist: str
    timestamp_precision: str = "exact"
    event_trading_date: str | None = None
    alignment_rule: str | None = None
    model_name: str
    prompt_version: str
    extracted_at: str


class GroundedExplanationLLM(BaseModel):
    """Structured plain-language research explanation strictly citing computed numbers."""

    headline_summary: str = Field(max_length=320)
    evidence_bullets: list[str] = Field(min_length=1, max_length=6)
    caveats_and_risks: list[str] = Field(min_length=1, max_length=5)
    cited_metrics: list[str] = Field(description="Exact metric key=value pairs cited from the computed JSON payload.")
