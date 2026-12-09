"""
Stoxy Earnings Calendar API
----------------------------
GET /earnings?symbols=RELIANCE,TCS&days_ahead=30
GET /earnings/{symbol}?days_ahead=90
"""

from fastapi import APIRouter, HTTPException, Query
from typing import List

from services.digest.earnings_calendar import get_earnings_calendar

router = APIRouter(prefix="/earnings", tags=["earnings"])


@router.get("/{symbol}")
def get_symbol_earnings(
    symbol: str,
    days_ahead: int = Query(default=30, ge=1, le=365),
):
    """Return upcoming earnings events and historical move stats for one symbol."""
    events = get_earnings_calendar([symbol.upper()], days_ahead=days_ahead)
    return {"symbol": symbol.upper(), "days_ahead": days_ahead, "events": events}


@router.get("")
def get_batch_earnings(
    symbols: str = Query(..., description="Comma-separated NSE tickers"),
    days_ahead: int = Query(default=30, ge=1, le=365),
):
    """Return upcoming earnings events for multiple symbols."""
    tickers = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not tickers:
        raise HTTPException(status_code=400, detail="symbols query param required")
    if len(tickers) > 47:
        raise HTTPException(status_code=400, detail="Maximum 47 symbols")

    events = get_earnings_calendar(tickers, days_ahead=days_ahead)
    return {"count": len(events), "days_ahead": days_ahead, "events": events}
