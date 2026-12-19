"""Application settings loaded from environment variables and .env."""

from functools import lru_cache
import os
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
_IS_VERCEL = bool(os.environ.get("VERCEL"))


class Settings(BaseSettings):
    """Typed runtime configuration for MarketMind AI."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM settings (Gemini via google-genai)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    prompt_version: str = "v1"

    # Mode: live or demo (demo replays committed cached real data)
    marketmind_mode: Literal["live", "demo"] = "live"

    # Storage paths (use writable /tmp on Vercel serverless runtime)
    database_path: str = "/tmp/marketmind/marketmind.db" if _IS_VERCEL else "data/cache/marketmind.db"
    prices_parquet_path: str = "/tmp/marketmind/prices.parquet" if _IS_VERCEL else "data/cache/prices.parquet"
    raw_cache_dir: str = "/tmp/marketmind/raw" if _IS_VERCEL else "data/cache/raw"
    demo_snapshot_dir: str = "data/demo_snapshot"

    # Quant / strategy defaults
    market_cutoff_ist: str = "15:30"
    default_holding_days: int = 5
    default_min_abn_vol_ratio: float = 1.5
    default_min_confidence: float = 0.70
    oos_split_ratio: float = 0.65

    # Indian equity delivery transaction cost defaults
    stt_rate: float = 0.001
    stamp_duty_buy_rate: float = 0.00015
    exchange_txn_rate: float = 0.0000325
    sebi_fee_rate: float = 0.000001
    brokerage_rate: float = 0.0
    gst_rate: float = 0.18
    dp_charge_sell_inr: float = 15.34
    slippage_bps: float = 5.0

    # CORS / Frontend
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Live Poller & Backlog Processor Settings (disabled on serverless Vercel)
    enable_live_poller: bool = not _IS_VERCEL
    live_quote_poll_seconds: int = 15
    live_news_poll_seconds: int = 180
    enable_backlog_processor: bool = not _IS_VERCEL
    backlog_batch_size: int = 20
    backlog_batch_delay_seconds: float = 2.0

    # Optional Google Cloud Storage persistence (Cloud Run)
    gcs_state_bucket: str = ""
    gcs_state_prefix: str = "state"

    def resolve_path(self, path_str: str) -> Path:
        """Resolve a relative path against BACKEND_DIR."""
        p = Path(path_str)
        return p if p.is_absolute() else (BACKEND_DIR / p)

    @property
    def db_file(self) -> Path:
        return self.resolve_path(self.database_path)

    @property
    def parquet_file(self) -> Path:
        return self.resolve_path(self.prices_parquet_path)

    @property
    def raw_cache_path(self) -> Path:
        return self.resolve_path(self.raw_cache_dir)

    @property
    def demo_snapshot_path(self) -> Path:
        return self.resolve_path(self.demo_snapshot_dir)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
