from fastapi import APIRouter, Query, HTTPException
from typing import Optional, Dict, Any
from datetime import datetime

from stocks.models.predict_xgboost import predict_xgboost
from core.config import load_stocks_config

router = APIRouter(prefix="/signals", tags=["Signals"])


@router.get("/{symbol}")
def full_stock_analysis(
    symbol: str,
    profile: str = Query(default="balanced"),
    horizons: Optional[str] = Query(
        None, description="Comma separated e.g. 1,5,21,63")
):
    """
    MAIN FEATURE ENDPOINT
    Returns full stock prediction:
      • Multi-horizon expected prices
      • Per-horizon direction
      • Confidence % (calibrated)
      • Price ranges (if available)
      • Explanations & uncertainty flag
    """
    result = predict_xgboost(symbol)

    if not result:
        raise HTTPException(
            status_code=404, detail="Prediction unavailable for symbol")

    cfg = load_stocks_config()
    default_horizons = cfg.get("multi_horizon", [1, 5, 21, 63])

    if horizons:
        try:
            used_h = [int(x.strip()) for x in horizons.split(",") if x.strip()]
        except:
            used_h = default_horizons
    else:
        used_h = default_horizons

    # Filter horizon_details
    horizon_details: Dict[str, Any] = {}
    for h in used_h:
        key = f"{h}d"
        if key in result.get("horizon_details", {}):
            horizon_details[key] = result["horizon_details"][key]

    return {
        "symbol": symbol.upper(),
        "as_of": datetime.utcnow().isoformat(),
        "model_version": result.get("model_version"),
        "current_price": result.get("current_price"),
        "overall_direction": result.get("direction"),
        "overall_confidence_score": result.get("confidence_score"),
        "is_uncertain": result.get("uncertainty", False),
        "multi_horizon": {
            "next_day_close": result.get("next_day_close"),
            "multi_day_close": result.get("multi_day_close", {})
        },
        "horizon_details": horizon_details,
        "explanation": result.get("explanation"),
        "profile_used": profile
    }
