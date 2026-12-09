from storage.db import execute
from datetime import date
import json


def log_prediction(
    symbol,
    horizon_days,
    base_price,
    expected_price,
    predicted_return_pct,
    predicted_direction,
    confidence_pct,
    prob_up,
    model_name,
    model_version,
    volatility=None,
    trend_strength=None,
    regime=None,
    feature_snapshot=None,
):
    """
    Persist a prediction snapshot for future evaluation.
    """

    prediction_date = date.today()

    # Target date = prediction_date + horizon
    target_date = date.fromordinal(
        prediction_date.toordinal() + horizon_days
    )

    # Optional: store feature snapshot as JSON
    if isinstance(feature_snapshot, dict):
        feature_snapshot = json.dumps(feature_snapshot)

    execute("""
        INSERT INTO prediction_snapshot (
            symbol,
            prediction_date,
            target_date,
            horizon_days,
            base_price,
            expected_price,
            predicted_return_pct,
            predicted_direction,
            confidence_pct,
            prob_up,
            model_name,
            model_version,
            volatility,
            trend_strength,
            regime,
            feature_snapshot,
            evaluated
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
    """, (
        symbol,
        prediction_date,
        target_date,
        horizon_days,
        base_price,
        expected_price,
        predicted_return_pct,
        predicted_direction,
        confidence_pct,
        prob_up,
        model_name,
        model_version,
        volatility,
        trend_strength,
        regime,
        feature_snapshot,
    ))
