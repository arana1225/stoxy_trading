"""
Stoxy Probabilistic Scenarios API
-----------------------------------
GET /scenarios/portfolio             — portfolio-level scenario aggregation (P3.1, auth required)
GET /scenarios/{symbol}/{horizon}    — full quantile distribution for one (symbol, horizon)
GET /scenarios/{symbol}              — scenarios for all horizons
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional

from core.config import load_stocks_config
from stocks.models.predict_quantile import predict_scenarios, predict_scenarios_all_horizons
from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

router = APIRouter(prefix="/scenarios", tags=["scenarios"])

_VALID_HORIZONS = {1, 5, 21, 63}


@router.get("/portfolio")
def get_portfolio_scenario(
    horizon: int = Query(21),
    user: UserClaims = Depends(get_current_user),
):
    """
    Aggregate quantile scenario bands across the user's live holdings.
    Returns portfolio-level q10–q90 bands and per-symbol breakdown.
    """
    try:
        from services.scenarios.portfolio_sim import get_portfolio_scenario
        return get_portfolio_scenario(user.id, horizon=horizon)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{symbol}/{horizon}")
def get_scenario(
    symbol: str,
    horizon: int,
):
    """
    Probabilistic scenario for a single (symbol, horizon).

    Returns q10/q25/q50/q75/q90 log-return quantiles, 50% and 80% confidence
    bands as % price moves, P(gain > 2%) / P(loss > 2%), and a scenario label.
    """
    symbol = symbol.upper().strip()

    if horizon not in _VALID_HORIZONS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid horizon {horizon}. Valid values: {sorted(_VALID_HORIZONS)}",
        )

    try:
        cfg = load_stocks_config()
        result = predict_scenarios(symbol, horizon, cfg=cfg)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    if "error" in result and len(result) <= 4:
        # Only error fields present — no usable prediction
        raise HTTPException(status_code=404, detail=result["error"])

    return result


@router.get("/{symbol}")
def get_all_scenarios(symbol: str):
    """
    Probabilistic scenarios for all configured horizons [1, 5, 21, 63].

    Horizons with no trained quantile model return an error entry rather than
    raising; the caller can render partial results.
    """
    symbol = symbol.upper().strip()

    try:
        cfg = load_stocks_config()
        result = predict_scenarios_all_horizons(symbol, cfg=cfg)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return result
