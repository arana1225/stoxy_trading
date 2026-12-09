"""
Interpretation module
---------------------

Contains:
 - Old functions used in backtests:
       recommendation()
       get_actual_recommendation()

 - New unified function used by /predict endpoint:
       recommendation_profile()
"""

from __future__ import annotations
from typing import Optional, Dict, Any
from core.config import load_stocks_config


# -----------------------------------------------------------------------------
# 1. NEW FUNCTION (required by /predict)
# -----------------------------------------------------------------------------
def recommendation_profile(
    profile: str,
    direction: Optional[str],
    confidence: Optional[float],
    current_price: Optional[float],
    future_price: Optional[float],
) -> Dict[str, Any]:
    """
    NEW unified interpretation function required by /predict endpoint.
    Returns BUY / SELL / HOLD based on:
        - risk profile
        - model direction
        - confidence (0..1)
        - expected return %

    This is what the /predict router calls.
    """

    # Defaults
    direction = (direction or "FLAT").upper()
    try:
        conf = float(confidence) if confidence is not None else 0.5
    except Exception:
        conf = 0.5
    conf = max(0.0, min(conf, 1.0))

    # Compute return %
    expected_return_pct = None
    if current_price and future_price:
        try:
            expected_return_pct = (
                float(future_price) - float(current_price)) / float(current_price) * 100.0
        except Exception:
            expected_return_pct = None

    # Load profile thresholds
    cfg = load_stocks_config().get("interpretation_params", {})
    prof_cfg = cfg.get("profiles", {}).get(profile, {})

    min_conf = float(prof_cfg.get("min_confidence", 0.60))
    min_ret = float(prof_cfg.get("min_return_pct", 2.0))

    # Decision logic
    if direction == "UP":
        if expected_return_pct is not None and expected_return_pct >= min_ret and conf >= min_conf:
            return {
                "action": "BUY",
                "direction": direction,
                "confidence": conf,
                "expected_return_pct": expected_return_pct,
                "target_price": float(future_price),
                "profile": profile,
                "note": "Expected upside with sufficient confidence.",
            }
        return {
            "action": "HOLD",
            "direction": direction,
            "confidence": conf,
            "expected_return_pct": expected_return_pct,
            "target_price": float(future_price) if future_price else None,
            "profile": profile,
            "note": "Upside too small or low confidence.",
        }

    elif direction == "DOWN":
        return {
            "action": "HOLD",
            "direction": direction,
            "confidence": conf,
            "expected_return_pct": expected_return_pct,
            "target_price": float(future_price) if future_price else None,
            "profile": profile,
            "note": "Downside expected; avoiding fresh entries.",
        }

    else:
        return {
            "action": "HOLD",
            "direction": direction,
            "confidence": conf,
            "expected_return_pct": expected_return_pct,
            "target_price": float(future_price) if future_price else None,
            "profile": profile,
            "note": "Flat/uncertain; model has no strong view.",
        }


# -----------------------------------------------------------------------------
# 2. OLD FUNCTIONS (KEEP FOR BACKTESTS)
# -----------------------------------------------------------------------------
def recommendation(predictions, current_price, period_days):
    """
    OLD function (still used by backtests). DO NOT REMOVE.
    """
    cfg = load_stocks_config()["interpretation_params"]
    confidence_threshold = cfg["confidence_threshold"]
    buy_threshold = cfg["buy_threshold_percent"]
    sell_threshold = cfg["sell_threshold_percent"]

    direction = predictions["direction"]
    confidence = predictions["confidence_score"]

    if period_days <= 7:
        future_price = predictions["multi_day_close"].get(
            f"{period_days}d", current_price)
    else:
        horizons = sorted(int(k[:-1])
                          for k in predictions["multi_day_close"].keys())
        nearest_horizon = min(horizons, key=lambda h: abs(h - period_days))
        future_price = predictions["multi_day_close"][f"{nearest_horizon}d"]

    price_change_percent = (future_price - current_price) / current_price * 100

    if direction == "UP" and confidence >= confidence_threshold and price_change_percent >= buy_threshold:
        return "Buy"
    elif direction == "DOWN" and confidence >= confidence_threshold and price_change_percent <= sell_threshold:
        return "Sell"
    else:
        return "Hold"


def get_actual_recommendation(
    past_price: float,
    future_price: float,
    threshold: float = 0.02
) -> str:
    """
    OLD backtest function. DO NOT REMOVE.
    """
    if past_price is None or future_price is None:
        return None

    price_change = (future_price - past_price) / past_price

    if price_change >= threshold:
        return "Buy"
    elif price_change <= -threshold:
        return "Sell"
    else:
        return "Hold"
