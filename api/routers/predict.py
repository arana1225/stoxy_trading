from fastapi import APIRouter, Query, HTTPException
from typing import Optional, Dict, Any
from datetime import datetime

from core.config import load_stocks_config
from storage.db import fetchall
from stocks.models.interpretation import recommendation_profile

router = APIRouter(prefix="/predict", tags=["predict"])


# -----------------------------------------------------------------------------
# Utility
# -----------------------------------------------------------------------------
def _normalize_symbol(sym: str) -> str:
    return (sym or "").strip().upper()


def _fetch_latest_predictions(symbol: str):
    rows = fetchall("""
        SELECT
            horizon_days,
            base_price,
            expected_price,
            predicted_return_pct,
            confidence_pct,
            predicted_direction,
            prob_up,
            model_version,
            prediction_date
        FROM prediction_snapshot
        WHERE symbol = ?
        ORDER BY prediction_date DESC
    """, (symbol,))

    if not rows:
        return None

    return rows


# -----------------------------------------------------------------------------
# MAIN /predict ENDPOINT
# -----------------------------------------------------------------------------
@router.get("/{symbol}")
def predict_symbol(
    symbol: str,
    horizons: Optional[str] = Query(None),
    profile: str = Query("balanced")
):

    symbol = _normalize_symbol(symbol)
    cfg = load_stocks_config()
    default_horizons = cfg.get("multi_horizon", [1, 5, 21, 63])

    # ------------------------
    # Parse horizons
    # ------------------------
    if horizons is None:
        H = default_horizons
    else:
        try:
            H = [int(h.strip()) for h in horizons.split(",") if h.strip()]
        except Exception:
            raise HTTPException(
                status_code=400,
                detail="Invalid horizons format"
            )

    # ------------------------
    # Fetch from DB
    # ------------------------
    rows = _fetch_latest_predictions(symbol)

    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No prediction available for {symbol}"
        )

    # ------------------------
    # Build structured output
    # ------------------------
    horizon_map = {}
    base_price = None
    prediction_date = None

    for row in rows:
        h, base, exp, ret, conf, direction, prob, version, p_date = row

        if base_price is None:
            base_price = base
            prediction_date = p_date

        horizon_map[h] = {
            "expected_price": exp,
            "return_pct": ret,
            "confidence_pct": conf,
            "direction": direction,
            "prob_up": prob,
            "model_version": version,
        }

    # ------------------------
    # Recommendations
    # ------------------------
    recommendations = {}

    for h in H:
        if h not in horizon_map:
            continue

        data = horizon_map[h]

        confidence = (data["confidence_pct"] or 0) / 100

        recommendations[str(h)] = recommendation_profile(
            profile=profile,
            direction=data["direction"],
            confidence=confidence,
            current_price=base_price,
            future_price=data["expected_price"]
        )

    # ------------------------
    # Final response
    # ------------------------
    return {
        "symbol": symbol,
        "as_of": str(prediction_date),
        "profile": profile,

        "current_price": base_price,

        "horizon_details": horizon_map,

        "recommendations": recommendations,

        "model_type": "xgboost"
    }
