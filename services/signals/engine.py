# services/signals/engine.py
"""
Signal Engine — interprets model predictions into user-facing actions.
Enhanced with:
  ✅ Profile-aware thresholds
  ✅ Proper direction confidence handling
  ✅ Clean integration with prediction_logger
"""

import logging
from datetime import datetime

from services.signals import profile_loader
from services.learning import prediction_logger

logger = logging.getLogger("signals.engine")


def interpret_with_profile(raw_signal: dict, profile: str = "balanced", symbol: str = None, horizon: str = "1d") -> str:
    """
    raw_signal must contain:
        - prob (0–1 directional probability)
        - pct_change (expected % movement)
        - expected_price (optional)
        - lower_price / upper_price (optional)

    Returns: "BUY" / "SELL" / "HOLD"
    """

    # --- Load thresholds ---
    thresholds = profile_loader.load_profile(profile) or {}
    conf_thr = float(thresholds.get("confidence_threshold", 0.6))
    buy_thr = float(thresholds.get("buy_threshold_percent", 0.01))
    sell_thr = float(thresholds.get("sell_threshold_percent", -0.01))

    # --- Extract fields safely ---
    prob = float(raw_signal.get("prob", 0))
    pct = float(raw_signal.get("pct_change", 0))
    exp_price = raw_signal.get("expected_price")
    low_price = raw_signal.get("lower_price")
    high_price = raw_signal.get("upper_price")

    # --- Decision logic ---
    decision = "HOLD"
    if prob >= conf_thr:
        if pct >= buy_thr:
            decision = "BUY"
        elif pct <= sell_thr:
            decision = "SELL"

    # Convert probability → %
    direction_confidence_pct = round(prob * 100, 2)

    # --- Log interpreted signal ---
    try:
        prediction_logger.log_prediction(
            symbol=symbol,
            horizon=horizon,
            predicted_direction=decision,
            confidence_score=prob,
            raw_probability=prob,
            expected_price=exp_price,
            lower_price=low_price,
            upper_price=high_price,
            model_name="xgboost_specialized",
            as_of=datetime.utcnow()
        )
    except Exception as e:
        logger.warning(f"[ENGINE] Failed to log prediction for {symbol}: {e}")

    # --- Debug trace ---
    logger.debug(
        f"[ENGINE] symbol={symbol}, profile={profile}, "
        f"prob={prob:.3f}, pct={pct:.3f} → decision={decision}, "
        f"conf={direction_confidence_pct:.2f}%"
    )

    return decision
