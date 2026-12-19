---
title: MarketMind AI API
emoji: 📈
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
short_description: NSE NIFTY 50 event-driven quant research FastAPI backend
---

# MarketMind AI — FastAPI Backend

Event-driven quantitative research engine for 20 NSE NIFTY 50 equities + Nifty 50 (`^NSEI`) benchmark:
- **Deterministic Quant Engine:** Market-model OLS (`[-120, -11]`), CAR event studies (`[-5, +10]`), parametric $t$-test & Wilcoxon tests, Indian equity delivery cost model, and chronological IS/OOS strategy backtester.
- **Grounded Gemini Extraction:** Structured corporate filing & financial news classification via `google-genai`.
- **Health & Docs:** `/api/health` and `/docs`.
