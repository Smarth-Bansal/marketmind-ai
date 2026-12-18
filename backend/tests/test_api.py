"""Integration tests for FastAPI endpoints using TestClient and isolated temp storage."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app.adapters.base import make_dedup_hash
from app.api.routes import set_service
from app.api.service import MarketMindService
from app.config import Settings
from app.db import get_connection, init_db, save_prices_parquet, upsert_raw_items
from app.main import create_app
from app.schemas.data import PriceBarSchema, RawNewsItemSchema
from app.schemas.events import GroundedExplanationLLM
from app.storage_gcs import backup_state_to_gcs, restore_state_from_gcs


class StubExplainer:
    def explain_bundle(self, bundle: dict) -> GroundedExplanationLLM:
        ev = bundle["event"]
        return GroundedExplanationLLM(
            headline_summary=f"{ev['ticker']} ({ev['event_type']}) evaluated across {bundle['event_study']['n_valid']} valid events.",
            evidence_bullets=[f"Event trading date: {ev['event_trading_date']}."],
            caveats_and_risks=["Small sample size; historical returns do not guarantee future performance."],
            cited_metrics=[f"n_valid={bundle['event_study']['n_valid']}"],
        )


def _seed_test_env(tmp_path: Path, with_explainer: bool = True) -> TestClient:
    db_file = tmp_path / "api_test.db"
    pq_file = tmp_path / "prices.parquet"
    settings = Settings(
        database_path=str(db_file),
        prices_parquet_path=str(pq_file),
        raw_cache_dir=str(tmp_path / "raw"),
        demo_snapshot_dir=str(tmp_path / "demo"),
        gemini_api_key="",
        gemini_model="gemini-3.8-flash",
    )
    init_db(settings, db_path=db_file)

    dates = pd.bdate_range("2025-01-01", periods=160).strftime("%Y-%m-%d").tolist()
    rng = np.random.default_rng(7)
    rm = rng.normal(0.0005, 0.008, len(dates))
    ri = 0.0002 + 1.1 * rm + rng.normal(0.0, 0.005, len(dates))
    bench_px = 24000.0 * np.cumprod(1.0 + rm)
    rel_px = 1300.0 * np.cumprod(1.0 + ri)

    bars: list[PriceBarSchema] = []
    for i, d in enumerate(dates):
        bars.append(PriceBarSchema(ticker="NIFTY50", date=d, open=float(bench_px[i]), high=float(bench_px[i]), low=float(bench_px[i]), close=float(bench_px[i]), adj_close=float(bench_px[i]), volume=1e7, source="test", fetched_at="2026-01-01T00:00:00Z"))
        vol = 5e6 if i == 135 else 1e6
        bars.append(PriceBarSchema(ticker="RELIANCE", date=d, open=float(rel_px[i]), high=float(rel_px[i]), low=float(rel_px[i]), close=float(rel_px[i]), adj_close=float(rel_px[i]), volume=vol, source="test", fetched_at="2026-01-01T00:00:00Z"))
    save_prices_parquet(bars, pq_file)

    conn = get_connection(db_file)
    d0 = dates[135]
    raw = RawNewsItemSchema(
        dedup_hash=make_dedup_hash("RELIANCE", "Reliance Q3 profit rises 18%", "https://example.com/ril"),
        source_adapter="nse_rss",
        source_name="NSE Announcements",
        ticker="RELIANCE",
        title="Reliance Q3 profit rises 18%",
        summary="Quarterly earnings approved.",
        url="https://example.com/ril",
        published_at_utc=f"{d0}T03:00:00Z",
        published_at_ist=f"{d0}T08:30:00+05:30",
        timestamp_precision="exact",
        raw_cache_key="k1",
        ingested_at="2026-01-01T00:00:00Z",
    )
    upsert_raw_items(conn, [raw])
    raw_id = conn.execute("SELECT id FROM raw_items LIMIT 1").fetchone()[0]
    conn.execute(
        """
        INSERT INTO extracted_events (
            raw_item_id, is_relevant_corporate_event, company, ticker, event_type,
            direction, sentiment_label, sentiment_score, confidence, key_catalyst,
            source_link, published_at_ist, event_trading_date, alignment_rule,
            model_name, prompt_version, extracted_at
        ) VALUES (?, 1, 'Reliance Industries Limited', 'RELIANCE', 'earnings', 'positive', 'bullish', 0.85, 0.92,
                  'Reliance Q3 profit rose 18% YoY.', 'https://example.com/ril', ?, ?, 'pre_open',
                  'gemini-3.8-flash', 'v1', '2026-01-01T00:00:00Z')
        """,
        (raw_id, f"{d0}T08:30:00+05:30", d0),
    )
    conn.commit()
    conn.close()

    svc = MarketMindService(settings=settings, explainer=StubExplainer() if with_explainer else None)
    set_service(svc)
    return TestClient(create_app())


def test_api_endpoints_end_to_end(tmp_path: Path) -> None:
    client = _seed_test_env(tmp_path, with_explainer=True)

    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}

    st = client.get("/api/status")
    assert st.status_code == 200
    assert st.json()["counts"]["extracted_events"] == 1
    assert st.json()["state_storage"] == "local"

    empty_cfg = Settings(gcs_state_bucket="")
    assert restore_state_from_gcs(empty_cfg) == {"db_restored": False, "parquet_restored": False}
    assert backup_state_to_gcs(empty_cfg) == {"db_backed_up": False, "parquet_backed_up": False}

    wl = client.get("/api/watchlist")
    assert wl.status_code == 200
    assert len(wl.json()["stocks"]) == 20

    evs = client.get("/api/events")
    assert evs.status_code == 200
    ev_list = evs.json()["events"]
    assert len(ev_list) == 1
    ev_id = ev_list[0]["id"]
    assert ev_list[0]["abn_vol_ratio_d0"] == 5.0

    es = client.get(f"/api/events/{ev_id}/study")
    assert es.status_code == 200
    assert es.json()["n_valid"] == 1

    bt = client.post("/api/backtest/run", json={})
    assert bt.status_code == 200
    assert bt.json()["full_period"]["n_trades"] == 1

    exp = client.post(f"/api/explain/{ev_id}")
    assert exp.status_code == 200
    assert "RELIANCE" in exp.json()["explanation"]["headline_summary"]

    sig = client.get("/api/signals/live")
    assert sig.status_code == 200
    sig_data = sig.json()
    assert len(sig_data["signals"]) == 1
    assert sig_data["signals"][0]["signal_status"] == "QUALIFIES_LONG_HYPOTHESIS"

    # Demo mode live quotes check (does not require outbound network)
    client.post("/api/mode", json={"mode": "demo"})
    lq = client.get("/api/live/quotes")
    assert lq.status_code == 200
    assert lq.json()["mode"] == "demo"

    # Trader desk + risk config + open/close/delete position lifecycle
    client.post("/api/mode", json={"mode": "live"})
    rc = client.put(
        "/api/trader/risk-config",
        json={
            "capital_inr": 200000.0,
            "max_loss_pct": 3.0,
            "trailing_activation_pct": 2.0,
            "trailing_drop_pct": 1.5,
            "max_position_pct": 20.0,
            "max_holding_days": 10,
            "exit_on_negative_news": True,
            "apply_to_open": True,
        },
    )
    assert rc.status_code == 200
    assert rc.json()["capital_inr"] == 200000.0

    opened = client.post(
        "/api/trader/positions",
        json={"ticker": "RELIANCE", "quantity": 10, "entry_price": 1000.0},
    )
    assert opened.status_code == 200
    pos_id = opened.json()["id"]

    desk = client.get("/api/trader/desk")
    assert desk.status_code == 200
    assert len(desk.json()["open_positions"]) == 1
    assert len(desk.json()["trade_ideas"]) >= 1

    closed = client.post(
        f"/api/trader/positions/{pos_id}/close",
        json={"exit_price": 1050.0, "exit_reason": "TEST_PROFIT"},
    )
    assert closed.status_code == 200
    assert closed.json()["realized_net_pnl_inr"] > 0

    deleted = client.delete(f"/api/trader/positions/{pos_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    # Verify DELETE /api/trader/positions/closed clears only closed positions and preserves open ones
    p_open = client.post("/api/trader/positions", json={"ticker": "RELIANCE", "quantity": 5, "entry_price": 1000.0}).json()
    p_close = client.post("/api/trader/positions", json={"ticker": "RELIANCE", "quantity": 5, "entry_price": 1000.0}).json()
    client.post(f"/api/trader/positions/{p_close['id']}/close", json={"exit_price": 1020.0, "exit_reason": "TEST"})
    cleared = client.delete("/api/trader/positions/closed")
    assert cleared.status_code == 200
    assert cleared.json()["cleared"] == 1
    desk_after = client.get("/api/trader/desk").json()
    assert len(desk_after["open_positions"]) == 1
    assert len(desk_after["closed_positions"]) == 0
    client.delete(f"/api/trader/positions/{p_open['id']}")


def test_explain_returns_503_when_gemini_key_missing(tmp_path: Path) -> None:
    client = _seed_test_env(tmp_path, with_explainer=False)
    ev_id = client.get("/api/events").json()["events"][0]["id"]
    resp = client.post(f"/api/explain/{ev_id}")
    assert resp.status_code == 503


def test_live_quotes_refresh_respects_14s_ttl(tmp_path: Path, monkeypatch) -> None:
    client = _seed_test_env(tmp_path, with_explainer=True)
    calls = {"count": 0}

    def fake_fetch(self, symbols):
        calls["count"] += 1
        return {
            "RELIANCE": {
                "ticker": "RELIANCE",
                "live_price": 1350.0 + calls["count"],
                "prev_close": 1340.0,
                "live_change_pct": 0.008,
                "live_volume": 1200000,
                "day_high": 1360.0,
                "quote_date": "2026-12-18",
                "fetched_at_ist": "2026-12-18T15:00:00+05:30",
            }
        }

    from app.adapters.yahoo_prices import YFinanceAdapter
    from app.api.routes import get_service

    monkeypatch.setattr(YFinanceAdapter, "fetch_live_quotes", fake_fetch)

    r1 = client.get("/api/live/quotes?force=false")
    assert r1.status_code == 200
    assert calls["count"] == 1
    assert r1.json()["quotes"]["RELIANCE"]["live_price"] == 1351.0

    # Immediate repeat within 14s should return cached quote without refetching
    r2 = client.get("/api/live/quotes?force=false")
    assert r2.status_code == 200
    assert calls["count"] == 1

    # Simulate 14+ seconds elapsed -> should refetch on force=false
    get_service()._live_quotes_monotonic -= 15.0
    r3 = client.get("/api/live/quotes?force=false")
    assert r3.status_code == 200
    assert calls["count"] == 2
    assert r3.json()["quotes"]["RELIANCE"]["live_price"] == 1352.0
