#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Ensure PYTHONPATH for runtime imports
if ! grep -q "PYTHONPATH" <<< "${PYTHONPATH:-}"; then
  export PYTHONPATH="$ROOT_DIR:${PYTHONPATH:-}"
fi

mkdir -p "$ROOT_DIR/services/db"

# 1) Create services/db/crud.py (idempotent overwrite)
cat > "$ROOT_DIR/services/db/crud.py" <<'PY'
import logging
from typing import Any, Dict
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from .session import SessionLocal
from .models import FeedbackEvent

logger = logging.getLogger(__name__)

def _filter_known_columns(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only keys that exist as mapped attrs on FeedbackEvent to avoid attribute errors."""
    allowed = {}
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
        logger.warning("log_feedback_event: nothing to insert (no matching columns).")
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
PY

# Helper: inject import if missing (after logging_utils import)
inject_import() {
  local file="$1"
  if ! grep -q "from services.db.crud import log_feedback_event" "$file"; then
    awk '
      BEGIN{added=0}
      {
        print $0
        if (!added && $0 ~ /^from[[:space:]]+core\.logging_utils[[:space:]]+import[[:space:]]+setup_logging/) {
          print "from services.db.crud   import log_feedback_event"
          added=1
        }
      }' "$file" > "$file.tmp" && mv "$file.tmp" "$file"
    echo "  + import injected in $(basename "$file")"
  else
    echo "  = import already present in $(basename "$file")"
  fi
}

# Helper: replace the first "return result" with logging block + return
inject_logging_before_return() {
  local file="$1"
  local model_name="$2"  # xgb | lstm | transformer

  # If already injected, skip
  if grep -q "log_feedback_event(event)" "$file"; then
    echo "  = logging already present in $(basename "$file")"
    return 0
  fi

  awk -v MODEL="$model_name" '
    BEGIN{done=0}
    {
      if (!done && $0 ~ /^[[:space:]]*return[[:space:]]+result[[:space:]]*$/) {
        indent = match($0, /[^[:space:]]/)-1
        pad = sprintf("%*s", indent, "")
        print pad "try:"
        print pad "    event = {"
        print pad "        \"user_id\": None,"
        print pad "        \"symbol\": symbol,"
        print pad "        \"model\": \"" MODEL "\","
        print pad "        \"horizon_days\": 1,"
        print pad "        \"predicted_direction\": result.get(\"direction\"),"
        print pad "        \"predicted_price\": result.get(\"next_day_close\"),"
        print pad "        \"confidence\": result.get(\"confidence_score\"),"
        print pad "        \"profile\": None,"
        print pad "        \"source\": \"" "predict_" MODEL "\","
        print pad "        \"notes\": str(result.get(\"multi_day_close\") or {})"
        print pad "    }"
        print pad "    log_feedback_event(event)"
        print pad "except Exception as _e:"
        print pad "    logger.debug(\"feedback logging skipped for \\'%s\\': %s\", symbol, _e)"
        print $0
        done=1
      } else {
        print $0
      }
    }' "$file" > "$file.tmp" && mv "$file.tmp" "$file"

  if grep -q "log_feedback_event(event)" "$file"; then
    echo "  + logging block injected in $(basename "$file")"
  else
    echo "  ! WARNING: could not inject logging in $(basename "$file") (no 'return result' found)"
  fi
}

# Targets
PRED_XGB="$ROOT_DIR/stocks/models/predict_xgboost.py"
PRED_LSTM="$ROOT_DIR/stocks/models/predict_lstm.py"
PRED_TRF="$ROOT_DIR/stocks/models/predict_transformer.py"

echo "==> Wiring feedback logging…"

for f in "$PRED_XGB" "$PRED_LSTM" "$PRED_TRF"; do
  if [[ ! -f "$f" ]]; then
    echo "  ! Skipping missing file: $f"
    continue
  fi
  inject_import "$f"
done

inject_logging_before_return "$PRED_XGB" "xgb"
inject_logging_before_return "$PRED_LSTM" "lstm"
inject_logging_before_return "$PRED_TRF"  "transformer"

echo "==> Done. Make sure DB is initialized:"
echo "    PYTHONPATH=\"$ROOT_DIR\" python3 scripts/init_sqlite.py"
