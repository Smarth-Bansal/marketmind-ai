# MarketMind AI — Cleanup, HDD Move & Full Uninstall Guide

Every file, Python/Node runtime, package cache, database, and build artifact created in this session is contained inside this project folder (`/Users/smarthbansal/MVP`).

---

## Current Disk Footprint (Verified Audit)
- **Project folder (`/Users/smarthbansal/MVP`)**: `~1.9 GB`
  - `.toolchain/` (`~991 MB`): standalone `uv`, relocatable Python 3.14, standalone Node.js `v22.14.0`, and `uv`/`pip`/`npm` caches
  - `backend/.venv/` (`~403 MB`): Python virtual environment
  - `backend/data/` (`~56 MB`): SQLite DB, Parquet OHLCV, raw XML/JSON cache, `yfinance` tz cache, and `demo_snapshot/`
  - `frontend/node_modules/` (`~380 MB`) & `frontend/.next/` (`~119 MB`)
- **External `~/Library/Caches/py-yfinance` & `~/Library/Caches/pip`**: `0 B` (already removed and redirected inside this folder)
- **Antigravity CLI session folder (optional to delete)**: `~/.gemini/antigravity-cli/brain/58fc54ae-19fd-4cc4-9eaa-f247a2cee0e2` (`~2.7 MB`)

---

## Option A — Move Project to an APFS External Hard Drive (Zero Laptop Storage)

Replace `/Volumes/YourAPFSDrive` with your mounted APFS external HDD name:

```bash
# 1. Stop any running backend/frontend processes
pkill -f "uvicorn app.main:app" || true
pkill -f "next" || true

# 2. Move the entire self-contained project folder to your APFS external drive
mv /Users/smarthbansal/MVP /Volumes/YourAPFSDrive/MarketMind-AI

# 3. Re-link backend/.venv to the new drive path (uses cached packages on the HDD)
cd /Volumes/YourAPFSDrive/MarketMind-AI
source ./env.sh
./scripts/bootstrap_portable.sh

# 4. Verify zero project files remain on internal SSD
ls -la /Users/smarthbansal/MVP 2>&1 || true
ls -la ~/Library/Caches/py-yfinance ~/Library/Caches/pip 2>&1 || true
```

---

## Option B — Delete Everything After Showcase (Restore Exact Pre-Project Storage)

> **Tip:** Copy this command block (or run `cd ~` first) before deleting the folder you are currently inside.

```bash
# 1. Move out of the project directory
cd ~

# 2. Stop any running dev or production servers
pkill -f "uvicorn app.main:app" || true
pkill -f "next" || true

# 3. Delete the entire project folder (code, .git, .toolchain, .venv, data, node_modules, .next, .env)
#    If you moved it to an external HDD, replace the path with /Volumes/YourAPFSDrive/MarketMind-AI
rm -rf /Users/smarthbansal/MVP

# 4. Defensive cleanup of external caches & temp logs (if any were ever recreated)
rm -rf ~/Library/Caches/py-yfinance ~/Library/Caches/pip /tmp/mm_*

# 5. (Optional) Delete Antigravity CLI session artifacts, plans, and transcripts for this conversation
rm -rf ~/.gemini/antigravity-cli/brain/58fc54ae-19fd-4cc4-9eaa-f247a2cee0e2
```

### If You Deployed to Google Cloud Run (Optional Cloud Cleanup)

```bash
# Run only if you deployed to GCP in Milestone 6
gcloud run services delete marketmind-api --region asia-south1 --quiet
gcloud run services delete marketmind-web --region asia-south1 --quiet
# Optionally remove secret / container images in Artifact Registry:
# gcloud secrets delete GEMINI_API_KEY --quiet
# gcloud artifacts repositories delete cloud-run-source-deploy --location asia-south1 --quiet
```

---

## Verification Commands (Confirm 0 Project Bytes Remain)

```bash
ls -ld /Users/smarthbansal/MVP ~/Library/Caches/py-yfinance ~/Library/Caches/pip 2>&1 || true
df -h /System/Volumes/Data
```
