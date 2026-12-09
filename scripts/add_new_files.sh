#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "[stoxy] Creating new files…"

mkdir -p scripts stocks/calibration stocks/explain api/routers

# 1) Daily retrain orchestration
cat > scripts/daily_retrain.sh <<'BASH'
#!/usr/bin/env bash
set -euo pipefail

PYTHON_BIN="${PYTHON_BIN:-python3}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$REPO_ROOT:$PYTHONPATH"

LOG_DIR="${REPO_ROOT}/stocks/outputs/logs"
TS="$(date '+%Y%m%d_%H%M%S')"
mkdir -p "$LOG_DIR"

echo "[stoxy] Daily retrain start @ $(date)"

# OPTIONAL: Enable when your fetchers are wired:
# ${PYTHON_BIN} -m stocks.data.fetch_ohlcv         | tee -a "${LOG_DIR}/daily_${TS}.log"
# ${PYTHON_BIN} -m stocks.features.build_features  | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Training XGBoost…"
${PYTHON_BIN} -m stocks.models.train_xgb_model     | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Training LSTM…"
${PYTHON_BIN} -m stocks.models.train_lstm_model    | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Training Transformer…"
${PYTHON_BIN} -m stocks.models.train_transformer   | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Backtesting…"
${PYTHON_BIN} -m stocks.backtesting.backtest_stocks | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Daily retrain done @ $(date)"
BASH
chmod +x scripts/daily_retrain.sh

# 2) Isotonic calibrator utilities
cat > stocks/calibration/__init__.py <<'PY'
# empty pkg init (calibration)
PY

cat > stocks/calibration/calibrator.py <<'PY'
import os
import joblib
import numpy as np
from sklearn.isotonic import IsotonicRegression

def fit_isotonic(y_true, y_prob):
    iso = IsotonicRegression(out_of_bounds='clip')
    iso.fit(np.asarray(y_prob).ravel(), np.asarray(y_true, dtype=float).ravel())
    return iso

def save_calibrator(calibrator, models_dir, symbol, name="xgb_direction_calibrator"):
    path = os.path.join(models_dir, f"{name}_{symbol}.pkl")
    joblib.dump(calibrator, path)
    return path

def load_calibrator(models_dir, symbol, name="xgb_direction_calibrator"):
    path = os.path.join(models_dir, f"{name}_{symbol}.pkl")
    if os.path.exists(path):
        return joblib.load(path)
    return None

def apply_calibration(calibrator, raw_prob):
    if calibrator is None:
        return float(raw_prob)
    raw = np.array(raw_prob, dtype=float).ravel()
    cal = calibrator.predict(raw)
    return float(cal[0]) if cal.size == 1 else cal.tolist()
PY

# 3) Friendly explainability for XGB
cat > stocks/explain/__init__.py <<'PY'
# empty pkg init (explain)
PY

cat > stocks/explain/xgb_explain.py <<'PY'
import numpy as np

def friendly_explanation_from_importances(feature_names, importances, top_k=3):
    if importances is None or len(importances) == 0:
        return "No strong drivers detected."
    idx = np.argsort(importances)[::-1][:top_k]
    tops = [feature_names[i] for i in idx if importances[i] > 0]
    if not tops:
        return "No strong drivers detected."
    pretty = []
    for f in tops:
        fl = f.lower()
        if "rsi" in fl:
            pretty.append("RSI momentum")
        elif "macd" in fl:
            pretty.append("MACD trend")
        elif "sentiment" in fl:
            pretty.append("Sentiment signals")
        elif "vol" in fl or "volat" in fl:
            pretty.append("Volatility pattern")
        else:
            pretty.append(f)
    return "Key drivers: " + ", ".join(pretty)
PY

# 4) Internal metrics router (JSON dashboard for MVP)
cat > api/routers/metrics.py <<'PY'
from fastapi import APIRouter, Query
from typing import Optional
from sqlalchemy.orm import Session
from datetime import datetime, timedelta

from services.db.session import get_session
from services.db.models import FeedbackEvent

router = APIRouter(prefix="/metrics", tags=["metrics"])

@router.get("/dashboard")
def dashboard(days: int = Query(30, ge=1, le=365)):
    """Internal-only MVP dashboard of feedback aggregates."""
    since = datetime.utcnow() - timedelta(days=days)
    with get_session() as s:  # type: Session
        rows = (
            s.query(FeedbackEvent)
             .filter(FeedbackEvent.created_at >= since)
             .all()
        )

    total = len(rows)
    by_symbol = {}
    for r in rows:
        sym = r.symbol
        d = by_symbol.setdefault(sym, {"count": 0, "helpful_yes": 0, "helpful_no": 0})
        d["count"] += 1
        if r.helpful is True:
            d["helpful_yes"] += 1
        elif r.helpful is False:
            d["helpful_no"] += 1

    for sym, d in by_symbol.items():
        denom = d["helpful_yes"] + d["helpful_no"]
        d["helpful_rate"] = (d["helpful_yes"] / denom) if denom else None

    return {
        "since_days": days,
        "total_feedback": total,
        "by_symbol": by_symbol,
        "notes": "Hook Brier/ECE summaries here once your backtest writes them."
    }
PY

echo "[stoxy] New files added successfully."
