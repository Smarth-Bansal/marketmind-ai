# MarketMind AI: Event-Driven Quantitative Research & Live Risk Co-Pilot for Indian Equities

- **Live Project Link (Cloud Run):** https://marketmind-web-ylt326l4rq-el.a.run.app *(Mirror: https://marketmind-ai.vercel.app)*
- **Public Demo Video (YouTube):** https://www.youtube.com/watch?v=5NSyFabwfYM
- **Public GitHub Repo:** https://github.com/Smarth-Bansal/marketmind-ai
- **Focus Theme & Stack:** Finance & AI for India | Google AI Studio (`google-genai` SDK, `gemini-3.8-flash`), Python 3.14, FastAPI, Pandas/NumPy/SciPy, SQLite WAL + Parquet, GCS, Next.js 15, Cloud Run (`asia-south1`)

---

## 1. Executive Summary

Retail equity traders in India face an asymmetric information and discipline challenge. Every session brings exchange filings, earnings releases, regulatory orders, and financial headlines across National Stock Exchange (NSE) large caps. Turning unstructured text into disciplined decisions requires answering three questions without hindsight or hidden costs:

1. **Catalyst Classification:** Which headlines are genuine corporate events versus SEO chatter or duplicate syndication?
2. **Historical Evidence:** When similar events occurred previously—aligned to an exact trading calendar with zero look-ahead bias—did the stock outperform after Indian delivery charges?
3. **Live Execution & Exit Discipline:** Once a position is opened, when should a hard loss limit force an exit, and when should profits be locked in after a stock peaks and reverses?

**MarketMind AI** is a cloud-deployed event-driven quantitative research workbench and live NSE trader co-pilot built on a strict rule: **Gemini 3.8 Flash only interprets text**, while **every return, abnormal volume ratio, event study statistic, Indian transaction cost, backtest curve, and exit alert is computed deterministically in Python**. Small samples (`N < 5`) are flagged explicitly, and database state persists across container restarts via Google Cloud Storage.

---

## 2. Why Naive LLM Trading Assistants Fail

Most LLM finance prototypes fail empirical evaluation for four structural reasons:

- **Numerical Hallucination:** Asking language models to compute Sharpe ratios, drawdowns, or cumulative abnormal returns (CAR) invites fabricated statistics.
- **Look-Ahead Contamination:** Mixing headlines published after the NSE `15:30 IST` close or coarse timestamps into same-day returns artificially inflates backtests. Even subtle leaks—such as including day-$t$ volume inside its own 20-day trailing average or estimating OLS market-model beta over the event window—corrupt results.
- **Ignoring Indian Delivery Friction:** Strategies that look positive on gross prices frequently lose money once Securities Transaction Tax (`0.1%` buy/sell), Stamp Duty (`0.015%` buy-only), NSE/SEBI fees, `18%` GST, Depository Participant charges (`₹15.34` per sell), and slippage are deducted.
- **Missing Exit Discipline:** Spotlighting entries is incomplete without monitoring a trader's max bearable loss (`%`) and peak-reached trailing pullbacks.

MarketMind AI addresses all four inside a unified workbench covering **20 NIFTY 50 large caps** plus the **Nifty 50 (`^NSEI`) benchmark**.

---

## 3. Architecture & Strict LLM-to-Quant Separation

### A. Ingestion & Cross-Source Deduplication
Four free, compliant adapters populate the local cache (`backend/app/adapters/`):
- **`YFinanceAdapter`**: Fetches daily OHLCV bars (`13,271` bars through `2026-12-18`) and 15-second batched live quotes (`live_price`, `day_high`, `live_volume`, `live_change_pct`).
- **`NSERssFilingsAdapter`**: Polls rolling official NSE corporate announcements and corporate actions RSS feeds.
- **`GoogleNewsRssAdapter` & `IndianFinancialRssAdapter`**: Collect company headlines and Indian financial press metadata while avoiding article scraping and preserving publisher links.

In `backend/app/extraction/pipeline.py`, SEO noise filtering and cross-source Jaccard deduplication (`is_canonical = 1`) condense `13,198` raw items into `12,227` canonical items before any LLM call.

### B. Blind Batched Classification (`gemini-3.8-flash`)
Canonical headlines run in batches of 10 (`BatchExtractedEventsLLM`, `classify_events_batch`) via `google-genai` with strict Pydantic `response_schema` outputs (`prompt_version = v1`). Crucially, **Gemini sees only headline metadata (`id`, `ticker`, `company`, `title`, `summary`, `published_at_ist`, `source_name`)—never stock prices, volumes, or forward returns**. Each item is labeled with `is_relevant_corporate_event`, `event_type` (`earnings`, `m_and_a`, `regulation`, `leadership`, `sector`, `non_material`), `direction`, `sentiment_score` (`[-1, 1]`), `confidence` (`[0, 1]`), and a `key_catalyst`. On the live Cloud Run database, `6,758` canonical items have already been processed, yielding `4,372` relevant corporate events while `5,469` queued items continue draining in the background.

In **Tab 4 (Event Study & Explanation)**, Gemini generates grounded plain-language briefs (`explain_event`) strictly from pre-computed JSON evidence (event metadata, $D_0$ signals, CAR table, and backtest metrics).

### C. Deterministic Quantitative Engine (`backend/app/quant/`)
- **NSE Calendar (`calendar.py`):** Derived from `^NSEI`. Post-close (`>= 15:30 IST`), weekend/holiday, and coarse historical items shift forward to the next NSE trading session ($D_0$).
- **Causal Signals (`signals.py`):** Computes `1d` returns, `5d`/`20d`/`60d` momentum, `20d` relative momentum vs Nifty 50, annualized `20d`/`60d` volatility, and causal abnormal volume (`Volume[t] / mean(Volume[t-20:t-1])`), excluding day $t$.
- **Market-Model Event Study (`event_study.py`):** Estimates OLS $(\hat{\alpha}_i, \hat{\beta}_i)$ over `[-120, -11]` (strictly ending 6 days before the `[-5, +10]` event window), computes CAR horizons (`[-5,-1]`, `[0,0]`, `[0,+1]`, `[0,+3]`, `[0,+5]`, `[0,+10]`), runs $t$-tests and Wilcoxon signed-rank tests (gated at `N >= 5`), and isolates prior similar events (`published_at_ist < target.published_at_ist`).
- **Indian Cost & OOS Backtester (`costs.py`, `backtest.py`):** Simulates long-only entries strictly at `Open[D0 + 1]`, with `max_d0_return` no-chase filtering, optional hard stop-loss and trailing profit-lock exits, full statutory Indian delivery charges, and chronological In-Sample / Out-of-Sample (`65% / 35%`) splits.

---

## 4. Empirical Backtest Reality Check

Honest research demands reporting negative as well as positive results. Running the default M&A + Earnings strategy (`min_abn_vol_ratio = 1.0`, `min_confidence = 0.75`, `holding_days = 10`, `max_d0_return = 1.5%`, `3.0%` stop-loss, `+2.0% / -1.5%` trailing profit-lock) across `2025-01-02` to `2026-12-18` demonstrates why transaction-cost modeling matters:

| Period | Date Range | Trades | Gross Return | Net Return | Nifty 50 Return | Win Rate | Indian Txn Costs |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Full Period** | `2025-01-02` to `2026-12-18` | 108 | +0.76% | **-6.09%** | +6.37% | 41.7% | ₹68,499 |
| **Out-of-Sample** | `2026-04-15` to `2026-12-18` | 80 | -3.72% | **-9.66%** | +6.18% | 38.8% | ₹49,996 |

Although full-period gross returns were slightly positive (`+0.76%`), `108` frequent round-trips paid `₹68,499` in statutory Indian charges and slippage, underperforming Nifty 50 (`+6.37%`). This empirical finding directly motivated adding selective setup filters and active trailing risk controls rather than blindly trading every headline.

---

## 5. Live Trade Desk & Active Risk Manager

To answer "what to buy, when to enter, and when to pull out" in live sessions, `risk_manager.py` and `TradeDesk.tsx` provide four deterministic guardrails:

1. **Setup Scoring (`build_trade_ideas`):** Ranks all 20 NSE stocks using live quotes, abnormal volume, momentum vs Nifty 50, and a configurable news lookback window (default `3` days). Stocks classify into `BUY_SETUP` (strong fresh M&A/earnings catalyst `conf >= 0.80, sent >= +0.45`, or broad trend outperformance), `WATCH_SETUP` (constructive setup or held back by the `+2.5%` intraday no-chase rule), `AVOID_NEGATIVE_NEWS` (material regulatory/earnings/M&A shocks), or `NEUTRAL`.
2. **Hard Max-Loss Stop:** Breaching `entry_price * (1 - max_loss_pct / 100)` raises a pulsing **`SELL NOW — Max Loss Limit Hit`** alert.
3. **Peak-Reached Trailing Profit-Lock:** Every 15 seconds, SQLite (`trader_positions`) updates `peak_price` (using `day_high` only for prior-day entries). Once gains cross `trailing_activation_pct` (`+2.0%`), a trailing floor arms at `peak_price * (1 - trailing_drop_pct / 100)`. Any pullback through that cushion triggers **`SELL NOW — Lock Profit (Dropped from Peak)`**.
4. **Severe Breaking-News Exit & What-If Simulator:** Post-entry regulatory shocks (`conf >= 0.75, sent <= -0.35`) or earnings/M&A shocks (`conf >= 0.80, sent <= -0.55`) raise an immediate exit warning. Traders can test exit prices interactively using the **What-If Simulator**, refresh after-cost unrealized P&L (**Refresh P&L**), or clear closed history (**Reset P&L**).

---

## 6. Cloud Persistence & Performance Engineering

MarketMind AI runs on **Google Cloud Run** (`marketmind-web` Next.js 15 proxy + `marketmind-api` FastAPI backend on `2 vCPU / 2 GiB`, `--cpu-boost`), syncing SQLite WAL (`marketmind.db`, ~22 MB) and `prices.parquet` to **Google Cloud Storage** (`storage_gcs.py`) via atomic `sqlite3.backup()` snapshots.

Early profiling revealed `HTTP 429` bursts when concurrent frontend requests triggered redundant `init_db()` writes, Parquet disk reloads, and row-by-row `iterrows()` loops. By caching DB initialization per inode, caching Parquet/signal lookups by file metadata, vectorizing `backtest.py` with NumPy, pushing `WHERE`/`LIMIT` and `ROW_NUMBER()` queries into indexed SQLite, enabling GZip, and lazy-loading UI tabs, deployed latency dropped sharply:

- **Concurrent Initial Mount (`status` + `trader/desk` + `watchlist`):** `0.183s` total (`0` errors)
- **`GET /api/trader/desk`:** `0.148s` (down from `0.52s`)
- **`GET /api/watchlist`:** `0.125s` (down from `0.44s`)
- **`GET /api/events?limit=100`:** `0.217s` (down from `1.57s`)
- **`POST /api/backtest/run`:** `0.552s` uncached / `0.170s` cached (down from `1.51s`), loaded on demand
- **15-Second Auto-Poll:** Cached-TTL (`14s`) `/api/live/quotes` keeps NIFTY 50, peaks, and live P&L fresh when the browser tab is active.

---

## 7. Limitations, Testing & Future Work

Every core invariant is verified by **`29 / 29` passing pytest tests** covering leakage guards, Indian cost arithmetic, event alignment, trailing profit-locks, batched Gemini extraction, and API endpoints, alongside a clean Next.js TypeScript production build. Caveats remain transparently disclosed in-app: the 20-stock watchlist carries NIFTY 50 survivorship bias, Yahoo Finance intraday quotes can lag ~15 minutes, and free RSS feeds cover rolling windows. Future work includes multi-year NSE archive backfill, sector-neutral factor controls, and webhook exit alerts.

MarketMind AI demonstrates that pairing **Gemini 3.8 Flash** strictly as a structured text parser with a **leak-proof Python quantitative engine** and **automated stop-loss/profit-lock discipline** delivers a fast, honest, research-grade co-pilot for Indian equities.
