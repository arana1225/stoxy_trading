import datetime as dt
from typing import Optional, Dict, Any
from services.db import db_session
from services.db.models_learning import PredictionLog
import logging

logger = logging.getLogger("learning.prediction_logger")


def log_prediction(
    symbol: str,
    horizon: Optional[str] = None,
    predicted_direction: Optional[str] = None,
    confidence_score: Optional[float] = None,
    raw_probability: Optional[float] = None,
    expected_price: Optional[float] = None,
    lower_price: Optional[float] = None,
    upper_price: Optional[float] = None,
    model_name: Optional[str] = "xgb",
    direction_confidence: Optional[float] = None,
    profile: Optional[str] = None,
    prob: Optional[float] = None,
    expected_pct: Optional[float] = None,
    decision: Optional[str] = None,
    timestamp: Optional[str] = None,
    as_of: Optional[dt.datetime] = None
) -> Optional[PredictionLog]:
    """
    Logs a prediction outcome to the database for monitoring / retraining feedback.

    Backward-compatible:
    - Can accept structured calls from `signals.engine` (decision-based)
      or legacy directional predictions from model evaluators.
    """

    try:
        # Normalize incoming fields
        direction = predicted_direction or decision or "HOLD"
        conf_score = confidence_score or direction_confidence or (
            prob * 100 if prob else None)
        as_of_time = as_of or (
            dt.datetime.fromisoformat(timestamp)
            if timestamp else dt.datetime.now(dt.timezone.utc)
        )

        row = PredictionLog(
            symbol=symbol.upper(),
            horizon=horizon or "t+1",
            predicted_direction=direction,
            confidence_score=conf_score or 0.0,
            raw_probability=raw_probability or prob or 0.0,
            expected_price=expected_price,
            lower_price=lower_price,
            upper_price=upper_price,
            model=model_name or "xgb",
            as_of=as_of_time,
        )

        # Optional: attach meta fields if available
        if profile:
            setattr(row, "profile", profile)

        if expected_pct is not None and hasattr(row, "expected_pct"):
            setattr(row, "expected_pct", expected_pct)

        db_session.add(row)
        db_session.commit()
        db_session.refresh(row)
        logger.debug(
            f"[LOG] Stored prediction → {symbol}, dir={direction}, conf={conf_score}")
        return row

    except Exception as e:
        logger.warning(f"[LOG] Failed to log prediction for {symbol}: {e}")
        try:
            # Safe fallback logging to file
            with open("output/logs/prediction_fallback.log", "a") as f:
                f.write(
                    f"{dt.datetime.utcnow().isoformat()} {symbol} {direction} "
                    f"{conf_score or 0} {expected_pct or 0}\n"
                )
        except Exception:
            pass
        return None
