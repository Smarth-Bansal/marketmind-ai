"""Gemini structured JSON client using google-genai SDK (text interpretation only)."""

from __future__ import annotations

import json
import time
from typing import Any

from google import genai
from google.genai import types

from app.config import Settings, get_settings
from app.schemas.events import (
    BatchExtractedEventsLLM,
    ExtractedEventLLM,
    ExtractionInput,
    GroundedExplanationLLM,
)
from app.watchlist import WATCHLIST_BY_TICKER, match_watchlist_ticker

EXTRACTION_SYSTEM_INSTRUCTION = (
    "You are a financial news and NSE corporate-filing classifier for Indian large-cap equities. "
    "Classify ONLY the information explicitly present in the provided headline/summary text. "
    "Never invent prices, returns, financial figures, or future outcomes. "
    "Map event_type strictly to one of: earnings, regulation, m_and_a, leadership, sector, non_material. "
    "Set is_relevant_corporate_event=false for generic market wraps, stock-price-today live trackers, or vague opinion blogs."
)

EXPLANATION_SYSTEM_INSTRUCTION = (
    "You are a quantitative research assistant summarizing computed empirical evidence for Indian equities. "
    "You MUST ONLY cite numbers and sample sizes explicitly provided in the input JSON. "
    "If sample_size is small or status is insufficient_sample, clearly state that evidence is inconclusive. "
    "Never give buy/sell advice or price targets; frame strictly as empirical research."
)


def build_extraction_prompt(item: ExtractionInput) -> str:
    """Construct text-only prompt for Gemini. Strictly excludes any price or volume data."""
    # Enforce schema boundary explicitly
    safe_payload = {
        "ticker_hint": item.ticker_hint or "UNKNOWN",
        "company_hint": item.company_hint or "UNKNOWN",
        "source_name": item.source_name,
        "published_at_ist": item.published_at_ist,
        "headline": item.title,
        "summary": item.summary[:600],
    }
    return (
        "Classify this Indian equity news/filing item into the required JSON schema.\n"
        f"Input:\n{json.dumps(safe_payload, ensure_ascii=False)}"
    )


def build_batch_extraction_prompt(items: list[ExtractionInput]) -> str:
    """Construct text-only batch prompt for Gemini. Strictly excludes any price or volume data."""
    safe_items = [
        {
            "raw_item_id": item.raw_item_id,
            "ticker_hint": item.ticker_hint or "UNKNOWN",
            "company_hint": item.company_hint or "UNKNOWN",
            "source_name": item.source_name,
            "published_at_ist": item.published_at_ist,
            "headline": item.title,
            "summary": item.summary[:400],
        }
        for item in items
    ]
    return (
        "Classify each Indian equity news/filing item below into the required JSON schema. "
        "Preserve the exact raw_item_id for every input item.\n"
        f"Inputs:\n{json.dumps(safe_items, ensure_ascii=False)}"
    )


def build_explanation_prompt(research_bundle: dict[str, Any]) -> str:
    """Construct grounded explanation prompt from deterministic Python metrics JSON."""
    return (
        "Write a concise, objective research explanation strictly citing the computed values below. "
        "Do not invent or extrapolate any numbers not present in this JSON.\n"
        f"Computed Research Bundle:\n{json.dumps(research_bundle, ensure_ascii=False, indent=2)}"
    )


class GeminiResearchClient:
    """Thin wrapper around google-genai SDK with structured JSON validation and retry."""

    def __init__(self, settings: Settings | None = None, client: Any | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.settings.gemini_api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Add it to .env before calling live Gemini extraction or explanation."
            )
        self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def classify_event(self, item: ExtractionInput, max_retries: int = 3) -> ExtractedEventLLM:
        """Classify a single news/filing item into ExtractedEventLLM."""
        client = self._get_client()
        prompt = build_extraction_prompt(item)
        last_err: Exception | None = None
        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(
                    model=self.settings.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=EXTRACTION_SYSTEM_INSTRUCTION,
                        response_mime_type="application/json",
                        response_schema=ExtractedEventLLM,
                        temperature=0.1,
                    ),
                )
                if getattr(response, "parsed", None) is not None and isinstance(response.parsed, ExtractedEventLLM):
                    result = response.parsed
                else:
                    result = ExtractedEventLLM.model_validate_json(response.text)
                return self._normalize_ticker(result, item)
            except Exception as exc:
                last_err = exc
                time.sleep(min(2.0 ** attempt, 6.0))
        raise RuntimeError(f"Gemini classification failed after {max_retries} attempts: {last_err}")

    def classify_events_batch(
        self,
        items: list[ExtractionInput],
        max_retries: int = 3,
    ) -> dict[int, ExtractedEventLLM]:
        """Classify multiple news/filing items in a single Gemini structured JSON call."""
        if not items:
            return {}
        client = self._get_client()
        prompt = build_batch_extraction_prompt(items)
        by_id = {item.raw_item_id: item for item in items}
        last_err: Exception | None = None
        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(
                    model=self.settings.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=EXTRACTION_SYSTEM_INSTRUCTION,
                        response_mime_type="application/json",
                        response_schema=BatchExtractedEventsLLM,
                        temperature=0.1,
                    ),
                )
                if getattr(response, "parsed", None) is not None and isinstance(response.parsed, BatchExtractedEventsLLM):
                    batch = response.parsed
                else:
                    batch = BatchExtractedEventsLLM.model_validate_json(response.text)

                results: dict[int, ExtractedEventLLM] = {}
                for entry in batch.items:
                    orig = by_id.get(entry.raw_item_id)
                    if orig is None:
                        continue
                    ev = ExtractedEventLLM(**entry.model_dump(exclude={"raw_item_id"}))
                    results[entry.raw_item_id] = self._normalize_ticker(ev, orig)
                return results
            except Exception as exc:
                last_err = exc
                time.sleep(min(2.0 ** attempt, 6.0))
        raise RuntimeError(f"Gemini batch classification failed after {max_retries} attempts: {last_err}")

    @staticmethod
    def _normalize_ticker(result: ExtractedEventLLM, item: ExtractionInput) -> ExtractedEventLLM:
        ticker = (result.ticker or "").upper().strip()
        if ticker not in WATCHLIST_BY_TICKER:
            matched = match_watchlist_ticker(f"{result.company} {item.title}") or item.ticker_hint
            if matched and matched in WATCHLIST_BY_TICKER:
                ticker = matched
        company = WATCHLIST_BY_TICKER[ticker].company_name if ticker in WATCHLIST_BY_TICKER else result.company
        return result.model_copy(update={"ticker": ticker or "UNKNOWN", "company": company})

    def explain_bundle(self, research_bundle: dict[str, Any], max_retries: int = 3) -> GroundedExplanationLLM:
        """Generate plain-language explanation strictly grounded in computed metrics."""
        client = self._get_client()
        prompt = build_explanation_prompt(research_bundle)
        last_err: Exception | None = None
        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(
                    model=self.settings.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=EXPLANATION_SYSTEM_INSTRUCTION,
                        response_mime_type="application/json",
                        response_schema=GroundedExplanationLLM,
                        temperature=0.1,
                    ),
                )
                if getattr(response, "parsed", None) is not None and isinstance(response.parsed, GroundedExplanationLLM):
                    return response.parsed
                return GroundedExplanationLLM.model_validate_json(response.text)
            except Exception as exc:
                last_err = exc
                time.sleep(min(2.0 ** attempt, 6.0))
        raise RuntimeError(f"Gemini explanation failed after {max_retries} attempts: {last_err}")
