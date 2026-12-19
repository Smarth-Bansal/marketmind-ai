#!/usr/bin/env python3
"""Hugging Face Spaces deployment helper for MarketMind AI backend.

Stores Hugging Face auth/cache strictly inside `.toolchain/caches/hf`.
Usage:
  backend/.venv/bin/python scripts/deploy_hf_space.py login
  backend/.venv/bin/python scripts/deploy_hf_space.py deploy [--space-name marketmind-api]
  backend/.venv/bin/python scripts/deploy_hf_space.py status [--space-name marketmind-api]
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
HF_CACHE_DIR = REPO_ROOT / ".toolchain" / "caches" / "hf"
HF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("HF_HOME", str(HF_CACHE_DIR))

from dotenv import dotenv_values  # noqa: E402
from huggingface_hub import HfApi  # noqa: E402
from huggingface_hub._login import _save_oauth_token  # noqa: E402
from huggingface_hub.utils._oauth_device import poll_device_token, request_device_code  # noqa: E402


def cmd_login() -> int:
    api = HfApi()
    try:
        info = api.whoami()
        if info and info.get("name"):
            print(f"Already logged in to Hugging Face as: {info['name']}", flush=True)
            return 0
    except Exception:
        pass

    device_info = request_device_code()
    print("=" * 68, flush=True)
    print("HUGGING FACE LOGIN REQUIRED:", flush=True)
    print(f"  1. Open URL: {device_info['verification_uri_complete']}", flush=True)
    print(f"  2. Confirm code: {device_info['user_code']}", flush=True)
    print("=" * 68, flush=True)
    print("Waiting for browser authorization...", flush=True)

    token_resp = poll_device_token(device_info)
    token_name, username = _save_oauth_token(token_resp)
    print(f"SUCCESS: Logged in to Hugging Face as '{username}' (saved '{token_name}').", flush=True)
    return 0


def cmd_deploy(space_name: str, wait_running: bool = True) -> int:
    api = HfApi()
    user_info = api.whoami()
    username = user_info["name"]
    repo_id = f"{username}/{space_name}"

    env_cfg = dotenv_values(REPO_ROOT / ".env")
    gemini_key = (env_cfg.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    gemini_model = (env_cfg.get("GEMINI_MODEL") or "gemini-3.8-flash").strip()

    print(f"Creating/updating public Docker Space: {repo_id} (cpu-basic free tier)...", flush=True)
    api.create_repo(
        repo_id=repo_id,
        repo_type="space",
        space_sdk="docker",
        space_hardware="cpu-basic",
        private=False,
        exist_ok=True,
    )

    space_vars = {
        "MARKETMIND_MODE": "live",
        "GEMINI_MODEL": gemini_model,
        "CORS_ORIGINS": "*",
        "ENABLE_LIVE_POLLER": "true",
        "LIVE_QUOTE_POLL_SECONDS": "15",
        "LIVE_NEWS_POLL_SECONDS": "600",
        "ENABLE_BACKLOG_PROCESSOR": "true",
        "BACKLOG_BATCH_SIZE": "10",
        "BACKLOG_BATCH_DELAY_SECONDS": "30.0",
    }
    for k, v in space_vars.items():
        api.add_space_variable(repo_id=repo_id, key=k, value=v)

    if gemini_key:
        api.add_space_secret(repo_id=repo_id, key="GEMINI_API_KEY", value=gemini_key)
        print("Configured GEMINI_API_KEY Space secret.", flush=True)
    else:
        print("WARNING: GEMINI_API_KEY is empty in .env; Space will run without live LLM extraction.", flush=True)

    print("Uploading backend files and demo snapshot to Hugging Face Space...", flush=True)
    api.upload_folder(
        repo_id=repo_id,
        repo_type="space",
        folder_path=BACKEND_DIR,
        allow_patterns=[
            "README.md",
            "Dockerfile",
            "requirements.txt",
            "app/**",
            "scripts/**",
            "data/demo_snapshot/**",
        ],
        ignore_patterns=[
            "**/__pycache__/**",
            "**/*.pyc",
            "**/.DS_Store",
        ],
        commit_message="Deploy MarketMind AI FastAPI backend",
    )

    s_info = api.space_info(repo_id=repo_id)
    host_url = s_info.host or f"https://{username.lower().replace('_', '-')}-{space_name.lower()}.hf.space"
    print(f"Space page: https://huggingface.co/spaces/{repo_id}", flush=True)
    print(f"Direct API host: {host_url}", flush=True)

    if not wait_running:
        return 0

    print("Waiting for Hugging Face Space Docker build to reach RUNNING...", flush=True)
    last_stage = None
    deadline = time.time() + 900
    while time.time() < deadline:
        rt = api.get_space_runtime(repo_id=repo_id)
        stage = rt.stage
        if stage != last_stage:
            print(f"  [HF Space stage] {stage}", flush=True)
            last_stage = stage
        if stage == "RUNNING":
            print(f"SUCCESS: Backend Space is RUNNING at {host_url}", flush=True)
            return 0
        if stage in {"BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR", "PAUSED", "STOPPED"}:
            print(f"ERROR: Space entered terminal stage: {stage} (raw={rt.raw})", flush=True)
            return 1
        time.sleep(8)

    print("Timed out waiting for RUNNING stage; check Space logs.", flush=True)
    return 1


def cmd_status(space_name: str) -> int:
    api = HfApi()
    username = api.whoami()["name"]
    repo_id = f"{username}/{space_name}"
    s_info = api.space_info(repo_id=repo_id)
    rt = api.get_space_runtime(repo_id=repo_id)
    print(f"Space: {repo_id}", flush=True)
    print(f"Stage: {rt.stage}", flush=True)
    print(f"Host:  {s_info.host}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("login")

    p_dep = sub.add_parser("deploy")
    p_dep.add_argument("--space-name", default="marketmind-api")
    p_dep.add_argument("--no-wait", action="store_true")

    p_st = sub.add_parser("status")
    p_st.add_argument("--space-name", default="marketmind-api")

    args = parser.parse_args()
    if args.cmd == "login":
        return cmd_login()
    if args.cmd == "deploy":
        return cmd_deploy(args.space_name, wait_running=not args.no_wait)
    if args.cmd == "status":
        return cmd_status(args.space_name)
    return 1


if __name__ == "__main__":
    sys.exit(main())
