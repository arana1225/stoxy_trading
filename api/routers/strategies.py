"""
Stoxy Strategy Library API
---------------------------
GET /strategies                        — list all available strategies
GET /strategies/{strategy_name}        — signals for one strategy (full universe)
GET /strategies/{strategy_name}/signal?symbols=A,B,C  — signals for specific symbols
"""

from fastapi import APIRouter, HTTPException, Query
from typing import Optional

from services.strategies import STRATEGY_REGISTRY
from services.strategies.runner import get_strategy_signals, get_all_strategy_signals

router = APIRouter(prefix="/strategies", tags=["strategies"])


@router.get("")
def list_strategies():
    """List all available rule-based strategies with metadata."""
    return {
        "count": len(STRATEGY_REGISTRY),
        "strategies": [cls.metadata() for cls in STRATEGY_REGISTRY.values()],
    }


@router.get("/{strategy_name}")
def get_signals(
    strategy_name: str,
    symbols: Optional[str] = Query(default=None, description="Comma-separated NSE tickers; defaults to full universe"),
):
    """Return live signals for a strategy across the given symbols."""
    if strategy_name not in STRATEGY_REGISTRY:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown strategy '{strategy_name}'. Available: {list(STRATEGY_REGISTRY.keys())}",
        )

    symbol_list = None
    if symbols:
        symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        if len(symbol_list) > 60:
            raise HTTPException(status_code=400, detail="Maximum 60 symbols per request")

    result = get_strategy_signals(strategy_name, symbols=symbol_list)
    if "error" in result and "signals" not in result:
        raise HTTPException(status_code=500, detail=result["error"])

    return result
