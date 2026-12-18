"""FastAPI router definitions."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.schemas import (
    ClosedPositionResponse,
    ClosePositionRequest,
    CreatePositionRequest,
    EvaluatedPositionResponse,
    EventsListResponse,
    ExplanationResponse,
    LiveQuotesResponse,
    LiveRefreshResponse,
    LiveSignalsResponse,
    ModeUpdateRequest,
    RuntimeStatusResponse,
    TraderDeskResponse,
    TraderRiskConfigSchema,
    TraderRiskConfigUpdateRequest,
    WatchlistResponse,
)
from app.api.service import MarketMindService
from app.schemas.quant import BacktestRequestSchema, BacktestResultSchema, EventStudyResultSchema

router = APIRouter(prefix="/api", tags=["MarketMind Research"])

_SERVICE_INSTANCE: MarketMindService | None = None


def get_service() -> MarketMindService:
    global _SERVICE_INSTANCE
    if _SERVICE_INSTANCE is None:
        _SERVICE_INSTANCE = MarketMindService()
    return _SERVICE_INSTANCE


def set_service(service: MarketMindService) -> None:
    global _SERVICE_INSTANCE
    _SERVICE_INSTANCE = service


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/status", response_model=RuntimeStatusResponse)
def status(svc: MarketMindService = Depends(get_service)) -> RuntimeStatusResponse:
    return svc.get_status()


@router.post("/mode")
def update_mode(payload: ModeUpdateRequest, svc: MarketMindService = Depends(get_service)) -> dict[str, str]:
    mode = svc.set_mode(payload.mode)
    return {"mode": mode}


@router.get("/watchlist", response_model=WatchlistResponse)
def watchlist(svc: MarketMindService = Depends(get_service)) -> WatchlistResponse:
    return svc.get_watchlist()


@router.get("/events", response_model=EventsListResponse)
def events(
    ticker: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    min_confidence: float = Query(default=0.0, ge=0.0, le=1.0),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    svc: MarketMindService = Depends(get_service),
) -> EventsListResponse:
    return svc.list_events(
        ticker=ticker,
        event_type=event_type,
        direction=direction,
        min_confidence=min_confidence,
        limit=limit,
        offset=offset,
    )


@router.get("/events/{event_id}/study", response_model=EventStudyResultSchema)
def event_study_detail(event_id: int, svc: MarketMindService = Depends(get_service)) -> EventStudyResultSchema:
    try:
        return svc.get_event_study_for_event(event_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/event-study/cohort", response_model=EventStudyResultSchema)
def cohort_event_study(
    ticker: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    svc: MarketMindService = Depends(get_service),
) -> EventStudyResultSchema:
    return svc.get_cohort_event_study(ticker=ticker, event_type=event_type, direction=direction)


@router.post("/backtest/run", response_model=BacktestResultSchema)
def run_backtest_endpoint(
    payload: BacktestRequestSchema,
    svc: MarketMindService = Depends(get_service),
) -> BacktestResultSchema:
    return svc.run_strategy_backtest(payload)


@router.post("/explain/{event_id}", response_model=ExplanationResponse)
def explain_event_endpoint(
    event_id: int,
    svc: MarketMindService = Depends(get_service),
) -> ExplanationResponse:
    try:
        return svc.explain_event(event_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/live/quotes", response_model=LiveQuotesResponse)
def live_quotes(
    force: bool = Query(default=False),
    svc: MarketMindService = Depends(get_service),
) -> LiveQuotesResponse:
    return svc.refresh_live_quotes(force=force)


@router.post("/live/refresh", response_model=LiveRefreshResponse)
def live_refresh(
    max_extract: int = Query(default=20, ge=0, le=50),
    include_google_news: bool = Query(default=True),
    svc: MarketMindService = Depends(get_service),
) -> LiveRefreshResponse:
    return svc.refresh_live_feed(max_extract=max_extract, include_google_news=include_google_news)


@router.get("/signals/live", response_model=LiveSignalsResponse)
def live_signals(
    limit: int = Query(default=30, ge=1, le=200),
    signal_status: str | None = Query(default=None),
    svc: MarketMindService = Depends(get_service),
) -> LiveSignalsResponse:
    return svc.get_live_signals(limit=limit, signal_filter=signal_status)


@router.get("/trader/desk", response_model=TraderDeskResponse)
def trader_desk(svc: MarketMindService = Depends(get_service)) -> TraderDeskResponse:
    return svc.get_trader_desk()


@router.put("/trader/risk-config", response_model=TraderRiskConfigSchema)
def update_trader_risk_config(
    payload: TraderRiskConfigUpdateRequest,
    svc: MarketMindService = Depends(get_service),
) -> TraderRiskConfigSchema:
    return svc.update_risk_config(payload)


@router.post("/trader/positions", response_model=EvaluatedPositionResponse)
def open_trader_position(
    payload: CreatePositionRequest,
    svc: MarketMindService = Depends(get_service),
) -> EvaluatedPositionResponse:
    try:
        return svc.open_position(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/trader/positions/{position_id}/close", response_model=ClosedPositionResponse)
def close_trader_position(
    position_id: int,
    payload: ClosePositionRequest,
    svc: MarketMindService = Depends(get_service),
) -> ClosedPositionResponse:
    try:
        return svc.close_position(position_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/trader/positions/closed")
def clear_closed_trader_positions(svc: MarketMindService = Depends(get_service)) -> dict[str, int]:
    return svc.clear_closed_positions()


@router.delete("/trader/positions/{position_id}")
def delete_trader_position(
    position_id: int,
    svc: MarketMindService = Depends(get_service),
) -> dict[str, object]:
    try:
        return svc.delete_position(position_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
