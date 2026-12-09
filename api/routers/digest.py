"""
Stoxy Daily Brief Digest API
-----------------------------
GET /digest/{symbol}          — full digest for one symbol
GET /digest/batch             — digest for a comma-separated list (max 20)
"""

import math
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from typing import Any

from services.digest.symbol_digest import build_symbol_digest

router = APIRouter(prefix="/digest", tags=["digest"])


def _sanitize(obj: Any) -> Any:
    """Recursively replace NaN/Inf floats with None so JSON serialisation never fails."""
    if isinstance(obj, float):
        return None if not math.isfinite(obj) else obj
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


@router.get("/{symbol}")
def get_symbol_digest(symbol: str):
    """Return the Daily Brief digest for a single NSE symbol."""
    result = build_symbol_digest(symbol.upper())
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return JSONResponse(content=_sanitize(result))


@router.get("")
def get_batch_digest(
    symbols: str = Query(..., description="Comma-separated NSE tickers, max 20"),
):
    """Return Daily Brief digests for up to 20 symbols."""
    tickers = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not tickers:
        raise HTTPException(status_code=400, detail="symbols query param required")
    if len(tickers) > 20:
        raise HTTPException(status_code=400, detail="Maximum 20 symbols per batch request")

    results = []
    for ticker in tickers:
        try:
            results.append(_sanitize(build_symbol_digest(ticker)))
        except Exception as exc:
            results.append({"symbol": ticker, "error": str(exc)})

    return JSONResponse(content={"count": len(results), "digests": results})
