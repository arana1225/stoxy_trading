#!/usr/bin/env bash
set -euo pipefail

# 1) Ensure scripts/ exists
mkdir -p scripts

# 2) Create an idempotent init script to create learning/performance tables
cat > scripts/init_learning_tables.py <<'PY'
#!/usr/bin/env python3
"""
Creates tables used by learning/performance logging (idempotent).
Run:
  export PYTHONPATH=$(pwd)
  python3 -m scripts.init_learning_tables
"""
from services.db import Base, engine
# If your ORM models live elsewhere, import them so metadata knows:
try:
    # typical locations (add others if you have them)
    from services.learning.performance_tracker import ModelPerformance  # noqa: F401
except Exception:
    pass

def main():
    Base.metadata.create_all(bind=engine)
    print("✅ Created/verified learning & performance tables.")

if __name__ == "__main__":
    main()
PY

# 3) Harden the performance tracker to avoid crashes if table is missing
#    - Catch OperationalError and warn instead of crashing training
#    - Provide a helper to ensure tables exist on first use
mkdir -p services/learning

# Only append/patch if file exists; otherwise create a minimal safe tracker
if [ -f services/learning/performance_tracker.py ]; then
  # Add safe guards by replacing log_performance with a try/except wrapper
  python3 - "$PWD/services/learning/performance_tracker.py" <<'PY'
import io, sys, re, pathlib
p = pathlib.Path(sys.argv[1])
src = p.read_text()

# If there's already a try/except around commit, we keep it. Otherwise we wrap.
if "def log_performance" in src and "OperationalError" not in src:
    src = src.replace(
        "def log_performance",
        "from sqlalchemy.exc import OperationalError\n\ndef log_performance"
    )
    # inject try/except around session operations
    src = re.sub(
        r"(db_session\.add\(.*?\)\s*db_session\.commit\(\))",
        r"try:\n        \1\n    except OperationalError as e:\n        # Graceful degrade if tables not yet created\n        from core.logging_utils import setup_logging\n        _log = setup_logging('learning.performance_tracker')\n        _log.warning('Model performance table missing; run python -m scripts.init_learning_tables. Skipping log. (%s)', e)\n        db_session.rollback()",
        src,
        flags=re.DOTALL
    )
    p.write_text(src)
    print("🔧 Patched services/learning/performance_tracker.py with safe guards.")
else:
    print("ℹ️ performance_tracker already guarded or not found; no changes.")
PY
else
  cat > services/learning/performance_tracker.py <<'PY'
from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, DateTime, JSON
from sqlalchemy.exc import OperationalError
from services.db import Base, db_session

class ModelPerformance(Base):
    __tablename__ = "model_performance"
    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String, index=True, nullable=False)          # e.g., "xgb_offline_monthly_TCS_sliding_short"
    version = Column(Integer, default=0)
    metrics = Column(JSON, nullable=False)                     # {"1d": 0.61, "ece": 0.04, ...}
    created_at = Column(DateTime, default=datetime.utcnow)

def log_performance(key: str, version: int, metrics: dict):
    """
    Best-effort logging. If table is missing, warn and continue.
    """
    try:
        mp = ModelPerformance(key=key, version=version, metrics=metrics)
        db_session.add(mp)
        db_session.commit()
    except OperationalError as e:
        from core.logging_utils import setup_logging
        log = setup_logging("learning.performance_tracker")
        log.warning("Model performance table missing; run python -m scripts.init_learning_tables. Skipping log. (%s)", e)
        db_session.rollback()
PY
  echo "🆕 Created minimal services/learning/performance_tracker.py"
fi

echo "✅ patch_fix_performance_tables.sh applied."
