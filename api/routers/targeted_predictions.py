"""
Phase 5 — Targeted Predictions API
-------------------------------------
GET /targeted/{symbol}
GET /targeted/{symbol}/{target_type}
GET /targeted/coverage

Tier: Pro+ only (Phase 5 calibrated ML predictions).
"""

from fastapi import APIRouter, HTTPException, Query
from typing import Optional

from stocks.models.predict_targeted import predict_targeted
from stocks.models.coverage_map import get_coverage_summary
from core.config import load_stocks_config

router = APIRouter(prefix="/targeted", tags=["targeted_predictions"])


@router.get("/coverage")
def coverage_map():
    """
    Return the full coverage map showing which (symbol, horizon, target_type)
    cells have READY / EXPERIMENTAL / NO_MODEL status.
    """
    cfg = load_stocks_config()
    return get_coverage_summary(cfg)


@router.get("/{symbol}")
def targeted_predictions(
    symbol: str,
    target_types: Optional[str] = Query(
        default=None,
        description="Comma-separated target types: excess_return,vol_adj_return. "
                    "Defaults to both.",
    ),
):
    """
    Return Phase 5 targeted regression predictions for a symbol.

    Only READY cells (models that passed all 6 governance gates) return
    actual predicted values. All other cells return no_trade=true with
    a reason code.

    Fields per horizon cell (when READY):
      - predicted_excess_return       : excess return vs NIFTY (decimal)
      - predicted_excess_return_pct   : same, in percent
      - signal                        : OUTPERFORM | UNDERPERFORM | NEUTRAL
      - signal_strength               : strong | moderate | weak
      - model_version, test_rmse, zero_pred_rmse, fit_status
    """
    symbol  = symbol.upper().strip()
    cfg     = load_stocks_config()
    allowed = set(cfg["underlyings"])
    if symbol not in allowed:
        raise HTTPException(
            status_code=404,
            detail=f"{symbol} not in universe. Available: {sorted(allowed)[:10]}...",
        )

    tt_list = None
    if target_types:
        tt_list = [t.strip() for t in target_types.split(",") if t.strip()]

    result = predict_targeted(symbol, cfg=cfg, target_types=tt_list)

    if "error" in result:
        raise HTTPException(status_code=503, detail=result["error"])

    return result


@router.get("/{symbol}/{target_type}")
def targeted_predictions_by_type(
    symbol: str,
    target_type: str,
):
    """
    Return Phase 5 predictions for a specific symbol + target type only.

    target_type: excess_return | vol_adj_return
    """
    symbol      = symbol.upper().strip()
    target_type = target_type.lower().strip()

    valid_types = {"excess_return", "vol_adj_return"}
    if target_type not in valid_types:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid target_type '{target_type}'. Must be one of: {sorted(valid_types)}",
        )

    cfg     = load_stocks_config()
    allowed = set(cfg["underlyings"])
    if symbol not in allowed:
        raise HTTPException(
            status_code=404,
            detail=f"{symbol} not in universe.",
        )

    result = predict_targeted(symbol, cfg=cfg, target_types=[target_type])

    if "error" in result:
        raise HTTPException(status_code=503, detail=result["error"])

    return result
