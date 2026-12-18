"""Persistent Google Cloud Storage sync for SQLite (marketmind.db) and Parquet (prices.parquet)."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import tempfile
import threading

from app.config import Settings, get_settings

_SYNC_LOCK = threading.Lock()


def _blob_name(prefix: str, filename: str) -> str:
    clean = prefix.strip("/")
    return f"{clean}/{filename}" if clean else filename


def restore_state_from_gcs(settings: Settings | None = None) -> dict[str, bool]:
    """Download marketmind.db and prices.parquet from GCS on cold start if configured."""
    cfg = settings or get_settings()
    if not cfg.gcs_state_bucket:
        return {"db_restored": False, "parquet_restored": False}

    db_restored = False
    parquet_restored = False
    try:
        from google.cloud import storage

        client = storage.Client()
        bucket = client.bucket(cfg.gcs_state_bucket)

        db_blob = bucket.blob(_blob_name(cfg.gcs_state_prefix, "marketmind.db"))
        if db_blob.exists():
            cfg.db_file.parent.mkdir(parents=True, exist_ok=True)
            for suffix in ("-wal", "-shm"):
                side = Path(str(cfg.db_file) + suffix)
                if side.exists():
                    side.unlink()
            with tempfile.NamedTemporaryFile(dir=str(cfg.db_file.parent), delete=False, suffix=".db.tmp") as tmp:
                tmp_path = Path(tmp.name)
            db_blob.download_to_filename(str(tmp_path))
            os.replace(tmp_path, cfg.db_file)
            db_restored = True

        pq_blob = bucket.blob(_blob_name(cfg.gcs_state_prefix, "prices.parquet"))
        if pq_blob.exists():
            cfg.parquet_file.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=str(cfg.parquet_file.parent), delete=False, suffix=".parquet.tmp") as tmp:
                tmp_pq = Path(tmp.name)
            pq_blob.download_to_filename(str(tmp_pq))
            os.replace(tmp_pq, cfg.parquet_file)
            parquet_restored = True
    except Exception:
        pass

    return {"db_restored": db_restored, "parquet_restored": parquet_restored}


def backup_state_to_gcs(settings: Settings | None = None) -> dict[str, bool]:
    """Safely snapshot SQLite (via sqlite3.backup) and Parquet to GCS."""
    cfg = settings or get_settings()
    if not cfg.gcs_state_bucket:
        return {"db_backed_up": False, "parquet_backed_up": False}

    if not _SYNC_LOCK.acquire(timeout=15.0):
        return {"db_backed_up": False, "parquet_backed_up": False}

    db_backed_up = False
    parquet_backed_up = False
    tmp_db_path = Path(tempfile.gettempdir()) / "marketmind_gcs_snapshot.db"
    try:
        from google.cloud import storage

        client = storage.Client()
        bucket = client.bucket(cfg.gcs_state_bucket)

        if cfg.db_file.exists():
            if tmp_db_path.exists():
                tmp_db_path.unlink()
            src = sqlite3.connect(str(cfg.db_file), timeout=30.0)
            dst = sqlite3.connect(str(tmp_db_path))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            bucket.blob(_blob_name(cfg.gcs_state_prefix, "marketmind.db")).upload_from_filename(str(tmp_db_path))
            db_backed_up = True

        if cfg.parquet_file.exists():
            bucket.blob(_blob_name(cfg.gcs_state_prefix, "prices.parquet")).upload_from_filename(str(cfg.parquet_file))
            parquet_backed_up = True
    except Exception:
        pass
    finally:
        if tmp_db_path.exists():
            try:
                tmp_db_path.unlink()
            except Exception:
                pass
        _SYNC_LOCK.release()

    return {"db_backed_up": db_backed_up, "parquet_backed_up": parquet_backed_up}


def trigger_async_backup(settings: Settings | None = None) -> None:
    """Kick off a non-blocking GCS state backup when GCS_STATE_BUCKET is configured."""
    cfg = settings or get_settings()
    if not cfg.gcs_state_bucket:
        return
    t = threading.Thread(target=backup_state_to_gcs, args=(cfg,), daemon=True)
    t.start()
