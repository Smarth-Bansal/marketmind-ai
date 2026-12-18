"""CLI script to deduplicate raw items and extract structured events via Gemini."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
from app.db import get_connection, init_db
from app.extraction.deduplicator import deduplicate_raw_items
from app.extraction.gemini_client import GeminiResearchClient
from app.extraction.pipeline import run_extraction_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Deduplicate raw news/filings and extract events via Gemini.")
    parser.add_argument("--limit", type=int, default=40, help="Max canonical uncached items to classify with Gemini.")
    parser.add_argument("--batch-size", type=int, default=10, help="Number of headlines to classify per Gemini API call.")
    parser.add_argument("--delay", type=float, default=4.0, help="Seconds to pause between Gemini calls (free-tier RPM pacing).")
    parser.add_argument(
        "--strategy",
        choices=("recent", "spread"),
        default="recent",
        help="Sampling strategy for pending canonical items ('recent' or chronological 'spread' across months).",
    )
    parser.add_argument("--dedup-only", action="store_true", help="Run deduplication and print cache stats without calling Gemini.")
    parser.add_argument("--save-demo-snapshot", action="store_true", help="Export extracted_events to data/demo_snapshot/extracted_events.json")
    args = parser.parse_args()

    settings = get_settings()
    init_db(settings)
    conn = get_connection(settings.db_file)
    try:
        if args.dedup_only:
            stats = deduplicate_raw_items(conn)
            print("Deduplication stats:", json.dumps(stats, indent=2))
            return

        if not settings.gemini_api_key:
            stats = deduplicate_raw_items(conn)
            print("Deduplication stats:", json.dumps(stats, indent=2))
            print(
                "\nGEMINI_API_KEY is not configured in .env. "
                "Add GEMINI_API_KEY to .env to run live Gemini structured extraction.",
                file=sys.stderr,
            )
            sys.exit(2)

        client = GeminiResearchClient(settings=settings)
        stats = run_extraction_pipeline(
            conn,
            classifier=client,
            settings=settings,
            limit=args.limit,
            delay_sec=args.delay,
            sample_strategy=args.strategy,
            batch_size=args.batch_size,
        )
        print("Extraction stats:", json.dumps(stats, indent=2))

        sample = conn.execute(
            """
            SELECT ticker, event_type, direction, sentiment_score, confidence, key_catalyst, published_at_ist
            FROM extracted_events
            WHERE is_relevant_corporate_event = 1
            ORDER BY published_at_ist DESC
            LIMIT 10
            """
        ).fetchall()
        print("\nSample relevant extracted events:")
        for r in sample:
            print(
                f"  [{r['published_at_ist'][:16]}] {r['ticker']:<10} {r['event_type']:<11} "
                f"{r['direction']:<8} conf={r['confidence']:.2f} | {r['key_catalyst'][:90]}"
            )

        if args.save_demo_snapshot:
            settings.demo_snapshot_path.mkdir(parents=True, exist_ok=True)
            rows = conn.execute(
                """
                SELECT e.*, r.source_name, r.source_adapter, r.title, r.url, r.timestamp_precision
                FROM extracted_events e
                JOIN raw_items r ON r.id = e.raw_item_id
                WHERE e.is_relevant_corporate_event = 1
                ORDER BY e.published_at_ist DESC, e.id DESC
                """
            ).fetchall()
            out_path = settings.demo_snapshot_path / "extracted_events.json"
            out_path.write_text(json.dumps([dict(r) for r in rows], indent=2), encoding="utf-8")
            print(f"\nSaved {len(rows)} extracted events -> {out_path}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
