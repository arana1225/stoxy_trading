import logging
from typing import Any, Dict
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from . import init_db
from .session import SessionLocal
from .models import FeedbackEvent

logger = logging.getLogger(__name__)

# Ensure feedback DB schema exists before first write.
init_db()


def _normalize_feedback_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize legacy and alias field names into the current FeedbackEvent schema."""
    normalized: Dict[str, Any] = {}
    meta: Dict[str, Any] = {}

    alias_map = {
        "model": "model_name",
        "notes": "user_note",
        "actual_price": "current_price",
        "predicted_direction": "rec",
        "action": "action_taken",
    }

    meta_keys = {"source", "model_version",
                 "decision", "model_decision", "profile"}

    for k, v in payload.items():
        if k in alias_map:
            normalized[alias_map[k]] = v
        elif k == "metadata":
            if isinstance(v, dict):
                meta.update(v)
        elif k in meta_keys:
            meta[k] = v
        else:
            normalized[k] = v

    if meta:
        normalized["meta"] = {**(normalized.get("meta") or {}), **meta}

    return normalized


def _filter_known_columns(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only keys that exist as mapped attrs on FeedbackEvent to avoid attribute errors."""
    allowed = {}
    payload = _normalize_feedback_payload(payload)
    for k, v in payload.items():
        if hasattr(FeedbackEvent, k):
            allowed[k] = v
    return allowed


def log_feedback_event(payload: Dict[str, Any]) -> bool:
    """
    Inserts a feedback/prediction event row into DB.
    Payload fields are filtered to match the FeedbackEvent model.
    Returns True on success, False on failure.
    """
    data = _filter_known_columns(payload)
    if not data:
        logger.warning(
            "log_feedback_event: nothing to insert (no matching columns).")
        return False
    db: Session = SessionLocal()
    try:
        evt = FeedbackEvent(**data)
        db.add(evt)
        db.commit()
        return True
    except SQLAlchemyError as e:
        db.rollback()
        logger.warning(f"log_feedback_event failed: {e}")
        return False
    finally:
        db.close()


def log_data_anomaly(payload: Dict[str, Any]) -> bool:
    """
    Logs data anomaly events (used by data quality engine)
    """
    db: Session = SessionLocal()
    try:
        evt = FeedbackEvent(**_filter_known_columns(payload))
        db.add(evt)
        db.commit()
        return True
    except SQLAlchemyError as e:
        db.rollback()
        logger.warning(f"log_data_anomaly failed: {e}")
        return False
    finally:
        db.close()
