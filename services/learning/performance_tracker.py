# services/learning/performance_tracker.py

import os
import math
import datetime as dt
from typing import Dict, Optional, Tuple

from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, Index
from sqlalchemy.orm import Session

from services.db.database import Base
from services.db import db_session
from services.db.models_learning import PredictionLog

# ---- Configurable thresholds (ENV overrides > code defaults) ----
THRESHOLDS = {
    "1d": 0.55,
    "5d": 0.57,
    "21d": 0.58,
    "63d": 0.60,
}


def _get_threshold(hz: str) -> float:
    # Allow env overrides like: STOXY_THRESH_1D=0.60
    key = f"STOXY_THRESH_{hz.upper()}"
    return float(os.getenv(key, THRESHOLDS.get(hz, 0.55)))


class ModelPerformance(Base):
    __tablename__ = "model_performance"

    id = Column(Integer, primary_key=True, autoincrement=True)
    model_name = Column(String, index=True, nullable=False)
    version = Column(Integer,           nullable=False)
    # "1d","5d","21d","63d"
    horizon = Column(String,            nullable=False)
    # directional accuracy 0..1
    accuracy = Column(Float,             nullable=False)
    pass_fail = Column(String,            nullable=False)  # "PASS" or "FAIL"
    threshold = Column(Float,             nullable=False)
    run_at = Column(DateTime, default=lambda: dt.datetime.now(
        dt.timezone.utc), index=True)

    __table_args__ = (
        # Quick lookups by (model,version,horizon,run_at)
        Index("ix_perf_model_ver_hz_run", "model_name",
              "version", "horizon", "run_at"),
    )


def log_performance(
    model_name: str,
    version: int,
    metrics: Dict[str, Optional[float]],
    *,
    session: Optional[Session] = None
) -> None:
    """
    Persist pass/fail per horizon for a given model/version.
    metrics: e.g. {"1d": 0.61, "5d": 0.58, "21d": None, "63d": 0.62}
    - None/NaN accuracy will be stored as -1.0 and marked FAIL.
    """
    s = session or db_session
    rows = []
    now = dt.datetime.now(dt.timezone.utc)

    for hz, acc in metrics.items():
        hz = str(hz).lower()  # normalize
        th = _get_threshold(hz)
        bad = (acc is None) or (isinstance(acc, float) and math.isnan(acc))
        safe_acc = (-1.0 if bad else float(acc))
        status = "PASS" if (not bad and safe_acc >= th) else "FAIL"

        rows.append(ModelPerformance(
            model_name=model_name,
            version=version,
            horizon=hz,
            accuracy=safe_acc,
            pass_fail=status,
            threshold=th,
            run_at=now,
        ))

    s.add_all(rows)
    s.commit()


# ---------- Helper: compute accuracy from PredictionLog and log ----------

def _window(start: Optional[dt.datetime], end: Optional[dt.datetime]) -> Tuple[dt.datetime, dt.datetime]:
    tznow = dt.datetime.now(dt.timezone.utc)
    if start is None:
        # default: last 30 days
        start = tznow - dt.timedelta(days=30)
    if end is None:
        end = tznow
    # ensure tz-aware
    if start.tzinfo is None:
        start = start.replace(tzinfo=dt.timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=dt.timezone.utc)
    return start, end


def compute_accuracy_from_logs(
    start: Optional[dt.datetime] = None,
    end: Optional[dt.datetime] = None,
    *,
    session: Optional[Session] = None,
    min_samples: int = 20,
) -> Dict[str, Optional[float]]:
    """
    Reads realized outcomes from PredictionLog and computes per-horizon accuracy.
    Uses rows where outcome is known (i.e., horizon matured & evaluated_at set).
    Returns dict like: {"1d": 0.61, "5d": 0.58, "21d": None, "63d": 0.62}
    None when sample size < min_samples.
    """
    s = session or db_session
    start, end = _window(start, end)

    q = (
        s.query(PredictionLog.horizon, PredictionLog.correct)
         .filter(PredictionLog.evaluated_at.isnot(None))
         .filter(PredictionLog.evaluated_at >= start)
         .filter(PredictionLog.evaluated_at <= end)
    )

    # aggregate in python (works across SQLite/Postgres)
    buckets: Dict[str, list] = {}
    for hz, correct in q:
        hz = (hz or "").lower()
        if hz not in ("1d", "5d", "21d", "63d"):
            continue
        buckets.setdefault(hz, []).append(bool(correct))

    out: Dict[str, Optional[float]] = {}
    for hz, arr in buckets.items():
        if len(arr) < min_samples:
            out[hz] = None
        else:
            out[hz] = sum(arr) / len(arr) if arr else None
    # ensure all horizons included
    for hz in ("1d", "5d", "21d", "63d"):
        out.setdefault(hz, None)

    return out


def monitor_and_log_from_prediction_log(
    model_name: str,
    version: int,
    *,
    start: Optional[dt.datetime] = None,
    end: Optional[dt.datetime] = None,
    session: Optional[Session] = None,
    min_samples: int = 20,
) -> Dict[str, Optional[float]]:
    """
    One-call convenience:
    1) compute per-horizon accuracy from realized outcomes,
    2) write pass/fail into model_performance,
    3) return the metrics dict for downstream decisions.
    """
    metrics = compute_accuracy_from_logs(
        start=start, end=end, session=session, min_samples=min_samples)
    log_performance(model_name, version, metrics, session=session)
    return metrics
