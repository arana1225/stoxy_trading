#!/usr/bin/env bash
set -e
echo "[stoxy] Installing Single Trade backend (DB + services + API)"

# --- DB Models ---
cat > services/db/models_single_trade.py <<'PY'
from sqlalchemy import Column, Integer, String, Float, Date
from services.db.session import Base

class DailyTopPick(Base):
    __tablename__ = "daily_top_picks"

    id = Column(Integer, primary_key=True, index=True)
    date = Column(Date, index=True, nullable=False)
    symbol = Column(String, nullable=False)
    entry_price = Column(Float, nullable=False)
    confidence = Column(Float, nullable=False)
    horizon = Column(Integer, nullable=False)
    expected_return = Column(Float, nullable=False)
PY

# --- Service Layer ---
mkdir -p services/single_trade
cat > services/single_trade/top_picks.py <<'PY'
import datetime
from sqlalchemy.orm import Session
from services.db.session import SessionLocal
from services.db.models_single_trade import DailyTopPick

# Placeholder: import your signal generation engine here
from services.signals.engine import generate_confident_signals

def get_daily_top_picks(tier: str = "free"):
    """
    Returns either:
      - Free: cached 5 picks for the day
      - Pro: full confident picks
    """
    db: Session = SessionLocal()
    today = datetime.date.today()

    if tier == "free":
        cached = db.query(DailyTopPick).filter(DailyTopPick.date == today).all()
        if cached:
            return [pick.__dict__ for pick in cached]

        # generate signals fresh
        signals = generate_confident_signals()
        top5 = signals[:5]

        # cache them
        for s in top5:
            db.add(DailyTopPick(
                date=today,
                symbol=s["symbol"],
                entry_price=s["entry_price"],
                confidence=s["confidence"],
                horizon=s["horizon"],
                expected_return=s["expected_return"]
            ))
        db.commit()
        return top5

    else:  # Pro
        signals = generate_confident_signals()
        return signals
PY

# --- Schemas ---
cat > schemas/single_trade.py <<'PY'
from pydantic import BaseModel
from typing import List

class SingleTradePick(BaseModel):
    symbol: str
    entry_price: float
    confidence: float
    horizon: int
    expected_return: float

class TopPicksResponse(BaseModel):
    date: str
    picks: List[SingleTradePick]
PY

# --- API Router ---
cat > api/routers/single_trade.py <<'PY'
from fastapi import APIRouter, Query
import datetime
from services.single_trade.top_picks import get_daily_top_picks
from schemas.single_trade import TopPicksResponse, SingleTradePick

router = APIRouter()

@router.get("/single_trade/top_picks", response_model=TopPicksResponse)
def top_picks(tier: str = Query("free", enum=["free","pro"])):
    signals = get_daily_top_picks(tier)
    today = datetime.date.today().isoformat()
    picks = [SingleTradePick(**s) for s in signals]
    return TopPicksResponse(date=today, picks=picks)
PY

echo "[stoxy] Single Trade backend installed. Run DB migration now:"
echo "  python3 scripts/init_sqlite.py"
