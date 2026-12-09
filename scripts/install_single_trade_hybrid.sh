#!/bin/bash
# scripts/install_single_trade_hybrid.sh
set -e

echo "[stoxy] Installing Hybrid Single Trade Feature…"

# --- DB Models ---
mkdir -p services/db
cat > services/db/single_trade_models.py <<'PY'
from sqlalchemy import Column, Integer, String, Float, Date, Boolean
from services.db.session import Base

class SingleTradePick(Base):
    __tablename__ = "single_trade_picks"
    id = Column(Integer, primary_key=True, index=True)
    symbol = Column(String, index=True)
    confidence = Column(Float)
    entry_price = Column(Float)
    horizon_days = Column(Integer)
    predicted_exit = Column(Float)
    created_at = Column(Date)
    valid_until = Column(Date)
    is_weekly = Column(Boolean, default=False)
PY

# --- Service Engine ---
mkdir -p services/trading
cat > services/trading/single_trade_hybrid.py <<'PY'
import datetime
from sqlalchemy.orm import Session
from services.db.single_trade_models import SingleTradePick
from stocks.models.predict_xgboost import predict_xgboost
from core.config import load_stocks_config

def generate_single_trade_picks(db: Session, symbols: list[str]):
    cfg = load_stocks_config()
    horizon = max(cfg["multi_horizon"])  # longest horizon (e.g. 63 days)

    picks = []
    for sym in symbols:
        preds = predict_xgboost(sym)
        if not preds: 
            continue
        conf = preds.get("confidence_score", 0)
        if conf < cfg["interpretation_params"]["balanced"]["confidence_threshold"]:
            continue
        next_close = preds.get("next_day_close")
        if not next_close: 
            continue
        pick = SingleTradePick(
            symbol=sym,
            confidence=conf,
            entry_price=next_close,
            horizon_days=horizon,
            predicted_exit=preds["multi_day_close"].get(f"{horizon}d"),
            created_at=datetime.date.today(),
            valid_until=datetime.date.today() + datetime.timedelta(days=1),
            is_weekly=False
        )
        db.add(pick)
        picks.append(pick)

    db.commit()
    return picks

def promote_weekly_picks(db: Session, max_picks: int = 5):
    """Rotate top 5 confident trades weekly."""
    today = datetime.date.today()
    top = (
        db.query(SingleTradePick)
        .filter(SingleTradePick.created_at == today)
        .order_by(SingleTradePick.confidence.desc())
        .limit(max_picks)
        .all()
    )
    for p in top:
        p.is_weekly = True
        p.valid_until = today + datetime.timedelta(days=7)
    db.commit()
    return top
PY

# --- API Routers ---
mkdir -p api/routers
cat > api/routers/single_trade.py <<'PY'
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from services.db.session import get_db
from services.db.single_trade_models import SingleTradePick
import datetime

router = APIRouter(prefix="/trades", tags=["Single Trade"])

@router.get("/single_picks")
def get_single_trade_picks(plan: str = "free", db: Session = Depends(get_db)):
    today = datetime.date.today()
    q = db.query(SingleTradePick).filter(SingleTradePick.valid_until >= today)
    if plan == "free":
        q = q.filter(SingleTradePick.is_weekly == True).limit(5)
    return q.order_by(SingleTradePick.confidence.desc()).all()
PY

# --- Scheduler Script ---
mkdir -p scripts
cat > scripts/daily_single_trade.sh <<'SH'
#!/bin/bash
# Run daily to refresh single trade picks
set -e
echo "[stoxy] Running daily single trade scan…"
python3 - <<'PY'
from services.db.session import SessionLocal
from services.User_Trading_Record.single_trade_hybrid import generate_single_trade_picks, promote_weekly_picks
from core.config import load_stocks_config

db = SessionLocal()
cfg = load_stocks_config()
symbols = cfg.get("underlyings", [])
new_picks = generate_single_trade_picks(db, symbols)
promote_weekly_picks(db, max_picks=5)
print(f"[stoxy] Generated {len(new_picks)} daily picks, promoted weekly picks.")
PY
SH
chmod +x scripts/daily_single_trade.sh

echo "[stoxy] Single Trade Hybrid Feature installed."
