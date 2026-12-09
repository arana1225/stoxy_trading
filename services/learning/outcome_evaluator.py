import datetime as dt
from typing import Tuple, Dict
from services.db import db_session
from services.db.models_learning import PredictionLog
from stocks.data_ingestion.fetch_stocks_ohlcv import fetch_close_price
from services.learning.adaptive_retrain import retrain_if_drift

# Horizon to offset days mapping (calendar days for MVP)
HORIZON_DAYS = {"1d": 1, "5d": 5, "21d": 21, "63d": 63}


def _expiry_date(as_of: dt.datetime, horizon: str) -> dt.date:
    """Return maturity date for a prediction based on horizon."""
    days = HORIZON_DAYS.get(horizon, 1)
    return as_of.date() + dt.timedelta(days=days)


def evaluate_due_predictions(now: dt.datetime | None = None) -> Dict[str, int]:
    """
    Evaluate matured predictions:
    - Fill realized prices, directions, and correctness
    - Trigger adaptive retrain if enough matured predictions exist
    Returns: summary dict {evaluated, correct, accuracy_pct}
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    q = db_session.query(PredictionLog).filter(
        PredictionLog.evaluated_at.is_(None))
    rows = q.all()

    if not rows:
        print("[OutcomeEvaluator] No pending predictions to evaluate.")
        return {"evaluated": 0, "correct": 0, "accuracy_pct": 0.0}

    evaluated, correct = 0, 0

    for r in rows:
        exp = _expiry_date(r.as_of, r.horizon)
        if exp > now.date():
            continue  # not matured yet

        # Fetch prices
        try:
            outcome_price = fetch_close_price(r.symbol, exp)
            start_price = fetch_close_price(r.symbol, r.as_of.date())
        except Exception as e:
            print(f"[OutcomeEvaluator] ⚠️ Skipping {r.symbol}: {e}")
            continue

        if not start_price or not outcome_price:
            continue

        # Compute realized direction
        delta = outcome_price - start_price
        outcome_dir = "UP" if delta > 0 else ("DOWN" if delta < 0 else "FLAT")
        realized_ret = delta / start_price
        is_correct = (outcome_dir == (r.predicted_direction or ""))

        # Fill DB fields
        r.outcome_price = outcome_price
        r.outcome_direction = outcome_dir
        r.realized_return = realized_ret
        r.correct = bool(is_correct)
        r.evaluated_at = now

        evaluated += 1
        if is_correct:
            correct += 1

    if evaluated == 0:
        print("[OutcomeEvaluator] Nothing matured yet.")
        return {"evaluated": 0, "correct": 0, "accuracy_pct": 0.0}

    try:
        db_session.commit()
        acc_pct = round(100 * correct / evaluated, 2)
        print(
            f"[OutcomeEvaluator] ✅ Evaluated={evaluated}, Correct={correct}, Acc={acc_pct}%")
    except Exception as e:
        db_session.rollback()
        print(f"[OutcomeEvaluator] ❌ Commit failed: {e}")
        return {"evaluated": evaluated, "correct": correct, "accuracy_pct": 0.0}

    # 🔄 Optional: trigger drift-based retrain
    if evaluated >= 50:  # only when enough new samples to judge drift
        print("[OutcomeEvaluator] 🔄 Running drift check & adaptive retrain...")
        retrain_result = retrain_if_drift(window_days=30)
        print(
            f"[OutcomeEvaluator] Retrain result: {retrain_result.get('status')}")

    return {"evaluated": evaluated, "correct": correct, "accuracy_pct": acc_pct}
