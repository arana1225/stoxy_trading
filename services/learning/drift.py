import datetime as dt
from typing import Dict, Tuple
from services.db import db_session
from services.db.models_learning import PredictionLog

DEFAULT_WINDOW_DAYS = 30
THRESHOLDS = {"1d": 0.55, "5d": 0.57, "21d": 0.58, "63d": 0.60}

def _since(days: int) -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)

def rolling_accuracy(window_days: int = DEFAULT_WINDOW_DAYS) -> Dict[str, float]:
    since = _since(window_days)
    out: Dict[str, float] = {}
    for hz in ["1d","5d","21d","63d"]:
        q = db_session.query(PredictionLog).filter(
            PredictionLog.horizon == hz,
            PredictionLog.evaluated_at.isnot(None),
            PredictionLog.as_of >= since
        )
        rows = q.all()
        if not rows:
            out[hz] = None
            continue
        total = len(rows)
        correct = sum(1 for r in rows if r.correct)
        out[hz] = correct / total if total else None
    return out

def drift_flags(window_days: int = DEFAULT_WINDOW_DAYS) -> Dict[str, bool]:
    acc = rolling_accuracy(window_days)
    flags = {}
    for hz, a in acc.items():
        th = THRESHOLDS.get(hz, 0.55)
        flags[hz] = (a is not None) and (a < th)
    return flags
