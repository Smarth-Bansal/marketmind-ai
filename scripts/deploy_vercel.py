#!/usr/bin/env python3
"""100% Free Public Deployment on Vercel Hobby (FastAPI Backend + Next.js Frontend).

Uses portable Node + Vercel CLI inside `.toolchain/` and reads secrets safely from `.env`
via stdin so API keys are never exposed on shell command lines.

Usage:
  backend/.venv/bin/python scripts/deploy_vercel.py backend
  backend/.venv/bin/python scripts/deploy_vercel.py frontend --backend-url https://...
  backend/.venv/bin/python scripts/deploy_vercel.py all
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
NODE_BIN_DIR = REPO_ROOT / ".toolchain" / "node" / "bin"
NODE_BIN = NODE_BIN_DIR / "node"
VERCEL_BIN = NODE_BIN_DIR / "vercel"
VERCEL_CFG = REPO_ROOT / ".toolchain" / "vercel-config"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = f"{NODE_BIN_DIR}:{REPO_ROOT / '.toolchain' / 'bin'}:{env.get('PATH', '')}"
    env["NEXT_TELEMETRY_DISABLED"] = "1"
    return env


def _vc_cmd(*args: str) -> list[str]:
    return [str(NODE_BIN), str(VERCEL_BIN), "-Q", str(VERCEL_CFG), *args]


def _run(args: list[str], *, cwd: Path, stdin_text: str | None = None, capture: bool = False) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        args,
        cwd=str(cwd),
        env=_env(),
        input=stdin_text,
        text=True,
        capture_output=True,
    )
    if not capture:
        if proc.stdout:
            print(proc.stdout, end="", flush=True)
        if proc.stderr:
            print(proc.stderr, end="", file=sys.stderr, flush=True)
    if proc.returncode != 0:
        if capture:
            if proc.stdout:
                print(proc.stdout, end="", flush=True)
            if proc.stderr:
                print(proc.stderr, end="", file=sys.stderr, flush=True)
        proc.check_returncode()
    return proc


def _set_env_var(cwd: Path, key: str, value: str, *, sensitive: bool = False) -> None:
    flags = [
        "env",
        "add",
        key,
        "--environment",
        "production,preview",
        "--force",
        "--yes",
    ]
    if sensitive:
        flags.append("--sensitive")
    else:
        flags.append("--no-sensitive")
    _run(_vc_cmd(*flags), cwd=cwd, stdin_text=value, capture=True)
    print(f"  Configured Vercel env var: {key} ({'secret' if sensitive else 'config'})", flush=True)


def _public_alias_for(deploy_url: str, cwd: Path) -> str:
    clean = deploy_url.strip().replace("https://", "").replace("http://", "").rstrip("/")
    proc = _run(_vc_cmd("inspect", clean, "--json"), cwd=cwd, capture=True)
    data = json.loads(proc.stdout)
    aliases = data.get("aliases") or []
    if aliases:
        # First alias is the shortest canonical production alias (e.g. marketmind-api-xyz.vercel.app)
        shortest = sorted(aliases, key=len)[0]
        return f"https://{shortest}"
    return f"https://{clean}"


def deploy_backend(project_name: str = "marketmind-api") -> str:
    print(f"=== Linking & Deploying FastAPI Backend ({project_name}) on Vercel ===", flush=True)
    _run(_vc_cmd("link", "--yes", "--project", project_name), cwd=BACKEND_DIR)

    cfg = dotenv_values(REPO_ROOT / ".env")
    gemini_key = (cfg.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    gemini_model = (cfg.get("GEMINI_MODEL") or "gemini-3.8-flash").strip()

    if gemini_key:
        _set_env_var(BACKEND_DIR, "GEMINI_API_KEY", gemini_key, sensitive=True)
    _set_env_var(BACKEND_DIR, "GEMINI_MODEL", gemini_model, sensitive=False)
    _set_env_var(BACKEND_DIR, "MARKETMIND_MODE", "live", sensitive=False)
    _set_env_var(BACKEND_DIR, "CORS_ORIGINS", "*", sensitive=False)

    print("Building and deploying FastAPI backend to Vercel Production...", flush=True)
    proc = _run(_vc_cmd("deploy", "--prod", "--yes"), cwd=BACKEND_DIR, capture=True)
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("https://")]
    if not lines:
        print(proc.stdout, flush=True)
        print(proc.stderr, file=sys.stderr, flush=True)
        raise RuntimeError("Could not find deployment URL in Vercel output")
    raw_url = lines[-1]
    _run(_vc_cmd("project", "protection", "disable", project_name, "--vercel-authentication"), cwd=BACKEND_DIR, capture=True)
    prod_url = _public_alias_for(raw_url, BACKEND_DIR)
    print(f"Backend deployment URL: {raw_url}", flush=True)
    print(f"Backend public alias:   {prod_url}", flush=True)
    return prod_url


def deploy_frontend(backend_url: str, project_name: str = "marketmind-ai") -> str:
    print(f"=== Linking & Deploying Next.js Frontend ({project_name}) on Vercel ===", flush=True)
    _run(_vc_cmd("link", "--yes", "--project", project_name), cwd=FRONTEND_DIR)
    _set_env_var(FRONTEND_DIR, "BACKEND_INTERNAL_URL", backend_url.rstrip("/"), sensitive=False)

    print("Building and deploying Next.js frontend to Vercel Production...", flush=True)
    proc = _run(_vc_cmd("deploy", "--prod", "--yes"), cwd=FRONTEND_DIR, capture=True)
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("https://")]
    if not lines:
        print(proc.stdout, flush=True)
        print(proc.stderr, file=sys.stderr, flush=True)
        raise RuntimeError("Could not find frontend deployment URL in Vercel output")
    raw_url = lines[-1]
    _run(_vc_cmd("project", "protection", "disable", project_name, "--vercel-authentication"), cwd=FRONTEND_DIR, capture=True)
    prod_url = _public_alias_for(raw_url, FRONTEND_DIR)
    print(f"Frontend deployment URL: {raw_url}", flush=True)
    print(f"Frontend public alias:   {prod_url}", flush=True)
    return prod_url


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="target", required=True)
    sub.add_parser("backend")
    p_fe = sub.add_parser("frontend")
    p_fe.add_argument("--backend-url", required=True)
    sub.add_parser("all")

    args = parser.parse_args()
    if args.target == "backend":
        deploy_backend()
        return 0
    if args.target == "frontend":
        deploy_frontend(args.backend_url)
        return 0
    if args.target == "all":
        be_url = deploy_backend()
        fe_url = deploy_frontend(be_url)
        print("\n=== DEPLOYMENT COMPLETE ===", flush=True)
        print(f"Public Backend API:  {be_url}", flush=True)
        print(f"Public Web App URL:  {fe_url}", flush=True)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
