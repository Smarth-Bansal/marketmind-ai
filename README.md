# MarketMind AI

**Live Public App (Vercel Free):** https://marketmind-ai-beta.vercel.app  
**Live Public API (Vercel Free):** https://marketmind-api-six.vercel.app  
**Live Cloud Run App:** https://marketmind-web-ylt326l4rq-el.a.run.app  
**Demo Video (YouTube):** https://www.youtube.com/watch?v=l5brxi85KVQ  
**GitHub Repository:** https://github.com/Smarth-Bansal/marketmind-ai

An event-driven quantitative research agent and live risk co-pilot for Indian equities (20 NSE NIFTY 50 large caps + Nifty 50 benchmark). It turns corporate announcements and financial news headlines into testable trading hypotheses backed by deterministic Python calculations.

> **Research Tool Only — Not Investment Advice:** MarketMind AI is an empirical research workbench, not a stock-tip app. **Gemini only interprets text** (structured event extraction and plain-language summaries grounded in computed metrics). Every return, abnormal return, signal, statistical test, transaction cost, and backtest is computed deterministically in Python (`pandas`, `numpy`, `scipy`). Never invent data or metrics; small samples (`N < 5`) are flagged explicitly.

---

## Architecture

- **Backend (`backend/`)**: Python 3.14, FastAPI (GZip + WAL SQLite caching), Pandas, NumPy, SciPy, SQLite (`marketmind.db`) + Parquet (`prices.parquet`) + raw response disk cache (`data/cache/raw/`) + optional Google Cloud Storage persistence (`storage_gcs.py`).
- **LLM (`backend/app/extraction/`)**: `google-genai` SDK with strict Pydantic `response_schema`, configured via `GEMINI_MODEL` in `.env` (default `gemini-3.8-flash`). Supports batched classification (`BatchExtractedEventsLLM`, `--batch-size 10`), SEO noise filtering, cross-source deduplication, and background backlog extraction.
- **Quant Engine & Live Risk Manager (`backend/app/quant/`)**:
  - `calendar.py`: NSE trading calendar derived from `^NSEI` with IST (`Asia/Kolkata`) market-close (`15:30 IST`) and coarse-timestamp look-ahead alignment.
  - `signals.py`: Trailing momentum (`5d`, `20d`, `60d`), relative momentum vs Nifty 50, realized volatility (`20d`, `60d` annualized), and causal abnormal volume (`Volume[t] / mean(Volume[t-20:t-1])`).
  - `event_study.py`: Market-model OLS estimated strictly on `[-120, -11]` (ending before event window `[-5, +10]`), CAR horizons (`[-5,-1]`, `[0,0]`, `[0,+1]`, `[0,+3]`, `[0,+5]`, `[0,+10]`), parametric $t$-test & Wilcoxon signed-rank test (gated at `N >= 5`), and strictly prior historical event comparison (`published_at_ist < target.published_at_ist`).
  - `costs.py`: Configurable Indian equity delivery charges (STT `0.1%` buy/sell, Stamp Duty `0.015%` buy-only, NSE transaction fee, SEBI fee, `18%` GST, sell-side DP charge `₹15.34`, slippage in bps).
  - `backtest.py`: Long-only strategy triggered by qualifying positive events with abnormal volume on $D_0$, entered strictly at `Open[D0 + 1]`, with no-chase (`max_d0_return`), hard stop-loss, trailing profit-lock exits, benchmarked against Nifty 50 with a chronological In-Sample / Out-of-Sample split.
  - `risk_manager.py`: Live Trade Desk advisor (`BUY_SETUP` / `WATCH_SETUP` / `AVOID_NEGATIVE_NEWS`), configurable hard max-loss stop-loss, peak-reached trailing profit-lock (`trailing_activation_pct` + `trailing_drop_pct`), severe breaking-news exit filter, and 15-second intraday/session quote tracking.
- **Frontend (`frontend/`)**: Next.js 15 App Router (TypeScript + Tailwind CSS + runtime `/api/[...path]` proxy) featuring **Live Trade Desk** (with What-If simulator, Refresh P&L, Reset P&L, and 15s auto-poll), Watchlist, Event Feed, Event-Study CAR Curve & Cohort Table, Strategy Backtest & OOS Split, Risk Profile & Disclosures, and Grounded Gemini Explanation.
- **Documentation & Live Deployment:** Live on Vercel Free Hobby (**https://marketmind-ai-beta.vercel.app**, API: **https://marketmind-api-six.vercel.app**) and Google Cloud Run (**https://marketmind-web-ylt326l4rq-el.a.run.app**). See [KAGGLE_WRITEUP.md](KAGGLE_WRITEUP.md) for the full technical report.
- **Demo Mode (`backend/data/demo_snapshot/`)**: Replays cached **real** prices, filings, and headlines cleanly labelled `DEMO MODE` when live feeds fail or `MARKETMIND_MODE=demo`.

---

## Free Data Sources & Known Limits

| Domain | Adapter | Tested Status | Limits & Usage Terms |
| :--- | :--- | :--- | :--- |
| Daily OHLCV + Nifty 50 (`^NSEI`) | `YFinanceAdapter` | Active (`HTTP 200`) | Unofficial Yahoo Finance endpoint; personal/research use; rate-limited under bursts; relies on Yahoo `Adj Close` corporate-action adjustments. |
| Corporate Filings | `NSERssFilingsAdapter` | Active (`HTTP 200`) | Rolling recent RSS window only (`Online_announcements.xml`, `Corporate_action.xml`); some items lack attachment links; NSE Terms restrict commercial redistribution; cloud IPs may be throttled. |
| Historical & Live Headlines | `GoogleNewsRssAdapter` | Active (`HTTP 200`) | Max ~100 items per query; headline + publisher + outbound link only (no body text); older items can emit coarse hour timestamps (shifted to next session under strict mode); preserve publisher links. |
| Financial Media RSS | `IndianFinancialRssAdapter` | Active (`HTTP 200`) | Rolling latest headlines from ET Markets, Livemint Markets, and Moneycontrol; headline metadata only per publisher copyright. |
| Excluded Sources | BSE API / GDELT | Blocked / Timed out | `api.bseindia.com` returned `HTTP 403`; GDELT Doc 2.0 timed out on SSL handshake. Both excluded from MVP critical path. |

---

## Known Limitations & Biases

1. **Survivorship Bias:** The 20-stock watchlist consists of current NIFTY 50 large caps, omitting delisted or demoted constituents.
2. **Look-Ahead Protection:** News published at or after `15:30 IST`, on NSE holidays/weekends, or with coarse historical timestamps aligns to the next trading session ($D_0$). Strategy entry occurs at `Open[D0 + 1]` after $D_0$ volume is observed. Gemini never sees price or volume data during classification.
3. **Small Sample Sizes:** Specific event-type/ticker cohorts may have `N < 5`; significance tests return `insufficient_sample` instead of misleading p-values.
4. **Not Investment Advice:** Output is strictly for quantitative research and educational evaluation.

---

## Setup & Running Locally (Zero-Footprint Portable Mode)

Every tool, package cache, and config can stay strictly inside this directory (ready to move onto an APFS external HDD):

```bash
# 1. Source portable environment (redirects Python/uv/pip/npm/yfinance/gcloud caches inside .toolchain/)
source ./env.sh

# 2. Bootstrap standalone Python 3.14 (via uv) and Node.js LTS inside .toolchain/
./scripts/bootstrap_portable.sh

# 3. Configure secrets
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=... (and optionally GEMINI_MODEL=gemini-3.8-flash)
```

### Run the End-to-End Pipeline

```bash
source ./env.sh
cd backend

# 1. Ingest daily OHLCV prices + Nifty 50 benchmark
.venv/bin/python scripts/ingest_prices.py --start 2024-06-01 --save-demo-snapshot

# 2. Ingest NSE corporate filings + financial news (+ bounded historical Google News backfill)
.venv/bin/python scripts/ingest_news.py --backfill --save-demo-snapshot

# 3. Deduplicate & classify canonical events via Gemini (requires GEMINI_API_KEY in .env)
.venv/bin/python scripts/extract_events.py --limit 100 --save-demo-snapshot

# 4. Compute causal daily signals, align events to NSE sessions, and run quant summary
.venv/bin/python scripts/run_quant_pipeline.py

# 5. Run all unit & API tests
.venv/bin/pytest -v

# 6. Start FastAPI backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal:
```bash
source ./env.sh
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`.

---

## Moving to an External APFS Drive & Clean Uninstall

- **Move to External HDD:** Move the entire folder to `/Volumes/<YourAPFSDrive>/MarketMind-AI`, then run `source ./env.sh && ./scripts/bootstrap_portable.sh` to re-link `backend/.venv` to `.toolchain/python` on the new path.
- **Complete Uninstall (Restore Laptop Storage):** Delete the project folder (or unplug the HDD) and run `./scripts/cleanup_host_caches.sh` (which removes `~/Library/Caches/py-yfinance` and `~/Library/Caches/pip` if any existed prior to using `env.sh`).

---

## 100% Free-Tier Deployment (No Google Cloud, No Credit Card)

### Option A — Full-Stack on Vercel Hobby (Recommended, Live Now)

Deploys **both** the FastAPI Python backend (Vercel Fluid Compute, Mumbai `bom1`, `2 GB` RAM, `300s` max duration, `/tmp` auto-seeded from `demo_snapshot/`) and the Next.js 15 frontend directly from the CLI with zero credit card:

- **Live Web App:** https://marketmind-ai-beta.vercel.app
- **Live FastAPI Backend:** https://marketmind-api-six.vercel.app (`/api/health`, `/docs`)

```bash
source ./env.sh
# Deploys backend (marketmind-api) + frontend (marketmind-ai) and wires BACKEND_INTERNAL_URL
backend/.venv/bin/python scripts/deploy_vercel.py all
```

### Option B — Render Free Tier + Vercel Hobby (`render.yaml`)

1. **Deploy FastAPI Backend on Render Free Tier (`render.yaml`):**
   - Go to [Render](https://dashboard.render.com/) -> **New +** -> **Blueprint** and connect your GitHub repository.
   - Render automatically detects [`render.yaml`](render.yaml) (`free` plan, `singapore` region, Docker runtime).
   - Enter your `GEMINI_API_KEY` when prompted and deploy. Render auto-seeds SQLite and `prices.parquet` on startup from `backend/data/demo_snapshot/`.
2. **Deploy Next.js 15 Frontend on Vercel Hobby:**
   - Go to [Vercel](https://vercel.com/new), import your GitHub repository, set **Root Directory** to `frontend`, and set `BACKEND_INTERNAL_URL=https://<your-render-app>.onrender.com`.

---

## Google Cloud Run Deployment

> **Security Note:** Never commit `GEMINI_API_KEY` or `.env` to a public GitHub repository. Pass API keys via `.env` locally or environment variables / Secret Manager on Google Cloud Run.

Using remote Google Cloud Build (`gcloud run deploy --source`, no local Docker VM needed):

```bash
# Optional: install portable gcloud inside .toolchain/
INSTALL_GCLOUD=1 ./scripts/bootstrap_portable.sh
source ./env.sh

gcloud auth login
gcloud config set project YOUR_GCP_PROJECT_ID

# 1. Deploy FastAPI Backend
gcloud run deploy marketmind-api \
  --source ./backend \
  --region asia-south1 \
  --allow-unauthenticated \
  --cpu 2 --memory 2Gi --cpu-boost --concurrency 80 --max-instances 1 \
  --set-env-vars "GEMINI_MODEL=gemini-3.8-flash,MARKETMIND_MODE=live,GCS_STATE_BUCKET=YOUR_STATE_BUCKET,GEMINI_API_KEY=YOUR_KEY"

# 2. Deploy Next.js Frontend (server-side proxy uses BACKEND_INTERNAL_URL)
gcloud run deploy marketmind-web \
  --source ./frontend \
  --region asia-south1 \
  --allow-unauthenticated \
  --memory 512Mi --cpu-boost \
  --set-env-vars "BACKEND_INTERNAL_URL=https://YOUR-API-URL.run.app"
```
