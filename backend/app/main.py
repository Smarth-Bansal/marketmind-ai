"""FastAPI application entrypoint for MarketMind AI."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.routes import get_service, router as api_router
from app.config import get_settings
from app.db import seed_cache_from_demo_snapshot
from app.storage_gcs import backup_state_to_gcs, restore_state_from_gcs


async def _quote_poller_loop() -> None:
    settings = get_settings()
    await asyncio.sleep(1.0)
    svc = get_service()
    while True:
        try:
            await asyncio.to_thread(svc.refresh_live_quotes, True)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        await asyncio.sleep(max(settings.live_quote_poll_seconds, 15))


async def _news_search_loop() -> None:
    settings = get_settings()
    svc = get_service()
    svc._news_search_active = True
    await asyncio.sleep(90.0)
    try:
        while True:
            try:
                await asyncio.to_thread(svc.refresh_live_feed, 20, True)
                if settings.gcs_state_bucket:
                    await asyncio.to_thread(backup_state_to_gcs, settings)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(max(settings.live_news_poll_seconds, 30))
    finally:
        svc._news_search_active = False


async def _backlog_extraction_loop() -> None:
    settings = get_settings()
    svc = get_service()
    if not settings.enable_backlog_processor or not settings.gemini_api_key:
        return
    svc._backlog_processor_active = True
    await asyncio.sleep(30.0)
    batches_since_sync = 0
    try:
        while True:
            sleep_sec = max(settings.backlog_batch_delay_seconds, 1.0)
            try:
                stats = await asyncio.to_thread(svc.process_news_backlog_batch, settings.backlog_batch_size)
                if stats.get("extracted", 0) > 0:
                    batches_since_sync += 1
                    if settings.gcs_state_bucket and batches_since_sync >= 10:
                        await asyncio.to_thread(backup_state_to_gcs, settings)
                        batches_since_sync = 0
                if stats.get("pending_selected", 0) == 0:
                    if settings.gcs_state_bucket and batches_since_sync > 0:
                        await asyncio.to_thread(backup_state_to_gcs, settings)
                        batches_since_sync = 0
                    sleep_sec = 60.0
                elif stats.get("failed", 0) > 0 and stats.get("extracted", 0) == 0:
                    sleep_sec = 60.0
            except asyncio.CancelledError:
                raise
            except Exception:
                sleep_sec = 60.0
            await asyncio.sleep(sleep_sec)
    finally:
        svc._backlog_processor_active = False


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    tasks: list[asyncio.Task] = []
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            restore_state_from_gcs(settings)
        except Exception:
            pass
        try:
            seed_cache_from_demo_snapshot(settings)
        except Exception:
            pass
        try:
            get_service()._load_prices_and_signals()
        except Exception:
            pass
    if settings.enable_live_poller and not os.environ.get("PYTEST_CURRENT_TEST"):
        tasks.append(asyncio.create_task(_quote_poller_loop()))
        tasks.append(asyncio.create_task(_news_search_loop()))
        if settings.enable_backlog_processor and settings.gemini_api_key:
            tasks.append(asyncio.create_task(_backlog_extraction_loop()))
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        if not os.environ.get("PYTEST_CURRENT_TEST") and settings.gcs_state_bucket:
            try:
                await asyncio.to_thread(backup_state_to_gcs, settings)
            except Exception:
                pass


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="MarketMind AI",
        description="Event-driven quantitative research agent for Indian NSE large-cap equities.",
        version="0.1.0",
        lifespan=lifespan,
    )

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()] or ["*"]
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=(origins != ["*"]),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "service": "MarketMind AI API",
            "status": "ok",
            "health": "/api/health",
            "docs": "/docs",
        }

    app.include_router(api_router)
    return app


app = create_app()
