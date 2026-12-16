# MarketMind AI

An event-driven quantitative research agent for Indian equities (NSE large caps). It transforms corporate filings and financial news headlines into testable trading hypotheses backed by deterministic Python calculations.

> **Research Tool Only — Not Investment Advice:** MarketMind AI does not provide stock tips or personalized financial advice. Gemini only interprets text; all returns, abnormal returns, statistical tests, transaction costs, and backtests are computed deterministically in Python.

## Known Limitations & Biases
- **Survivorship Bias:** The 20-stock watchlist consists of current NIFTY 50 large-cap constituents, excluding delisted or demoted companies.
- **Timestamp Precision:** Historical news RSS entries may carry coarse publication timestamps; strict look-ahead rules shift post-close (`>= 15:30 IST`) and coarse historical entries to the next NSE trading session.
- **Free Data Constraints:** Live feeds (Yahoo Finance, NSE RSS, Google News RSS, Indian financial RSS) are subject to rate limits, rolling feed windows, and non-commercial research terms. See data-adapter documentation for details.

## Setup
*(Full setup, API, UI, and Cloud Run deployment instructions will be completed as milestones progress.)*
