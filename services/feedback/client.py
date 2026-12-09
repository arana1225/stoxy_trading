from __future__ import annotations
from typing import Optional, Dict, Any
from contextlib import contextmanager

from services.db import init_db
from services.db.session import SessionLocal
from services.db.models import FeedbackEvent

init_db()


@contextmanager
def _session_scope():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def log_feedback_event(
    *,
    user_id: Optional[str],
    symbol: str,
    model: str,
    source: str,
    horizon_days: Optional[int],
    action: Optional[str],
    confidence: Optional[float],
    predicted_price: Optional[float],
    current_price: Optional[float],
    actual_price: Optional[float] = None,
    notes: Optional[str] = None,
) -> int:
    """
    Persist a single feedback/prediction event. Returns the new row id.
    """
    meta = {}
    if source is not None:
        meta["source"] = source
    if actual_price is not None:
        meta["actual_price"] = actual_price

    with _session_scope() as s:
        row = FeedbackEvent(
            user_id=user_id,
            symbol=symbol,
            model_name=model,
            horizon_days=horizon_days,
            action_taken=action,
            confidence=confidence,
            predicted_price=predicted_price,
            current_price=current_price,
            user_note=notes,
            meta=meta or None,
        )
        s.add(row)
        s.flush()
        return row.id
    *,
    user_id: Optional[str],
    symbol: str,
    model: str,
    source: str,
    horizon_days: Optional[int],
    action: Optional[str],
    confidence: Optional[float],
    predicted_price: Optional[float],
    current_price: Optional[float],
    actual_price: Optional[float] = None,
    notes: Optional[str] = None,


) -> int:
    """
    Persist a single feedback/prediction event. Returns the new row id.
    """
    with _session_scope() as s:
        row = FeedbackEvent(
            user_id = user_id,
            symbol = symbol,
            model = model,
            source = source,
            horizon_days = horizon_days,
            action = action,
            confidence = confidence,
            predicted_price = predicted_price,
            current_price = current_price,
            actual_price = actual_price,
            notes = notes,
        )
        s.add(row)
        s.flush()
        return row.id
