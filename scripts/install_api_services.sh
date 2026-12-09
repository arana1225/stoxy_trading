#!/usr/bin/env bash
set -euo pipefail

ROOT="$(pwd)"

new_file () {
  local path="$1"
  shift
  local content="$*"
  if [[ -f "$path" ]]; then
    echo "SKIP (exists): $path"
  else
    mkdir -p "$(dirname "$path")"
    printf "%s" "$content" > "$path"
    echo "ADD: $path"
  fi
}

# ---------- storage layer (SQLite via SQLAlchemy) ----------
new_file "storage/db.py" "$(cat <<'PY'
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# Default to local SQLite for beta; can be overridden via STOXY_DB_URL env var
import os
DB_URL = os.getenv("STOXY_DB_URL", "sqlite:///storage/stoxy.db")

engine = create_engine(DB_URL, future=True, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
PY
)"

new_file "storage/models.py" "$(cat <<'PY'
from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean
from storage.db import Base

class UserProfile(Base):
    __tablename__ = "user_profiles"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String, unique=True, nullable=False)
    risk_profile = Column(String, default="balanced")   # conservative | balanced | aggressive
    created_at = Column(DateTime, default=datetime.utcnow)

class SignalRecord(Base):
    __tablename__ = "signals"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True, nullable=True)
    symbol = Column(String, index=True, nullable=False)
    period_days = Column(Integer, nullable=False)
    recommendation = Column(String, nullable=False)     # Buy/Hold/Sell/No-Trade
    confidence = Column(Float, nullable=True)
    predicted_price = Column(Float, nullable=True)
    current_price = Column(Float, nullable=True)
    source_model = Column(String, nullable=True)        # xgb|lstm|transformer|stacker
    created_at = Column(DateTime, default=datetime.utcnow)

class AlertRule(Base):
    __tablename__ = "alerts"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    symbol = Column(String, index=True, nullable=False)
    rule_type = Column(String, nullable=False)          # price_target | pct_change | confidence_drop
    rule_value = Column(Float, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class PaperOrder(Base):
    __tablename__ = "paper_orders"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True, nullable=True)
    symbol = Column(String, index=True, nullable=False)
    side = Column(String, nullable=False)               # BUY or SELL
    qty = Column(Float, nullable=False)
    price = Column(Float, nullable=False)
    status = Column(String, default="filled")
    created_at = Column(DateTime, default=datetime.utcnow)
PY
)"

# ---------- schemas ----------
new_file "schemas/signal.py" "$(cat <<'PY'
from typing import Optional, Dict
from pydantic import BaseModel, Field

class SignalIn(BaseModel):
    user_id: Optional[str] = None
    symbol: str
    period_days: int = Field(ge=1, le=90)
    profile: Optional[str] = None   # conservative|balanced|aggressive
    model: Optional[str] = None     # xgb|lstm|transformer|stacker

class SignalOut(BaseModel):
    symbol: str
    period_days: int
    recommendation: str
    confidence: float
    predicted_price: float
    current_price: float
    source_model: str
    extras: Dict[str, float] = {}
PY
)"

new_file "schemas/trade.py" "$(cat <<'PY'
from pydantic import BaseModel, Field
from typing import Optional

class OrderIn(BaseModel):
    user_id: Optional[str] = None
    symbol: str
    side: str = Field(regex="^(BUY|SELL)$")
    qty: float = Field(gt=0)
    price: float = Field(gt=0)

class OrderOut(BaseModel):
    order_id: int
    status: str
PY
)"

new_file "schemas/alert.py" "$(cat <<'PY'
from pydantic import BaseModel, Field
from typing import Optional

class AlertIn(BaseModel):
    user_id: str
    symbol: str
    rule_type: str = Field(regex="^(price_target|pct_change|confidence_drop)$")
    rule_value: float

class AlertOut(BaseModel):
    id: int
    is_active: bool
PY
)"

# ---------- services: signals ----------
new_file "services/signals/engine.py" "$(cat <<'PY'
from typing import Dict, Any, Optional
from core.config import load_stocks_config
from stocks.models.predict_xgboost import predict_xgboost
from stocks.models.predict_lstm import predict_lstm
try:
    from stocks.models.predict_transformer import predict_transformer
except Exception:
    predict_transformer = None

from stocks.models.interpretation import recommendation as rec_fn

def _pick_model(name: Optional[str]):
    if name == "xgb":
        return predict_xgboost
    if name == "lstm":
        return predict_lstm
    if name == "transformer" and predict_transformer:
        return predict_transformer
    # default: XGB first, fallback LSTM
    def _stacked(symbol: str, features=None):
        res = predict_xgboost(symbol, features) or {}
        if not res:
            res = predict_lstm(symbol, features) or {}
        return res
    return _stacked

def build_signal(symbol: str, period_days: int, user_profile: Optional[str], model: Optional[str]) -> Dict[str, Any]:
    cfg = load_stocks_config()
    predict = _pick_model(model)
    preds = predict(symbol) or {}
    if not preds:
        return {}

    # best-effort current price: caller should pass row, but we fallback
    current_price = preds.get("current_price") or preds.get("next_day_close") or 0.0
    profile = user_profile or "balanced"
    # Use interpretation profile from config; recommendation() should read from config too
    rec = rec_fn(
        predictions=preds,
        current_price=current_price,
        period_days=period_days,
        profile=profile
    )

    # pick a future price
    if period_days == 1 and "next_day_close" in preds:
        fut = float(preds["next_day_close"])
    else:
        # nearest available horizon
        multi = preds.get("multi_day_close", {})
        if multi:
            nearest = min(multi.keys(), key=lambda k: abs(int(k[:-1]) - period_days))
            fut = float(multi[nearest])
        else:
            fut = float(preds.get("next_day_close", 0.0))

    return {
        "symbol": symbol,
        "period_days": period_days,
        "recommendation": rec.get("label", rec if isinstance(rec, str) else "Hold"),
        "confidence": float(rec.get("confidence", preds.get("confidence_score", 0.0))) if isinstance(rec, dict) else float(preds.get("confidence_score", 0.0)),
        "predicted_price": float(fut),
        "current_price": float(current_price),
        "source_model": model or "stacked",
        "extras": {
            "raw_confidence": float(preds.get("confidence_score", 0.0)),
        },
    }
PY
)"

# ---------- services: alerts ----------
new_file "services/alerts/service.py" "$(cat <<'PY'
from sqlalchemy.orm import Session
from storage.models import AlertRule

def create_alert(db: Session, user_id: str, symbol: str, rule_type: str, rule_value: float) -> AlertRule:
    alert = AlertRule(user_id=user_id, symbol=symbol, rule_type=rule_type, rule_value=rule_value)
    db.add(alert)
    db.commit()
    db.refresh(alert)
    return alert

def list_alerts(db: Session, user_id: str):
    return db.query(AlertRule).filter(AlertRule.user_id == user_id).all()

def deactivate_alert(db: Session, alert_id: int) -> bool:
    row = db.query(AlertRule).get(alert_id)
    if not row:
        return False
    row.is_active = False
    db.commit()
    return True
PY
)"

# ---------- services: trading ----------
new_file "services/trading/risk.py" "$(cat <<'PY'
def position_size(balance: float, risk_per_trade: float, stop_pct: float) -> float:
    """
    Basic fixed fractional sizing.
    balance: account equity
    risk_per_trade: fraction (e.g., 0.01 for 1%)
    stop_pct: e.g. 0.03 means 3% stop distance
    """
    risk_amt = balance * risk_per_trade
    if stop_pct <= 0:
        return 0.0
    return max(risk_amt / stop_pct, 0.0)
PY
)"

new_file "services/trading/broker_adapters/base.py" "$(cat <<'PY'
from dataclasses import dataclass

@dataclass
class Order:
    symbol: str
    side: str   # BUY|SELL
    qty: float
    price: float

class BrokerAdapter:
    def place_order(self, order: Order) -> dict:
        raise NotImplementedError

    def cancel_order(self, order_id: str) -> bool:
        raise NotImplementedError
PY
)"

new_file "services/trading/broker_adapters/paper.py" "$(cat <<'PY'
from datetime import datetime
from sqlalchemy.orm import Session
from services.User_Trading_Record.broker_adapters.base import BrokerAdapter, Order
from storage.models import PaperOrder

class PaperBroker(BrokerAdapter):
    def __init__(self, db: Session):
        self.db = db

    def place_order(self, order: Order) -> dict:
        row = PaperOrder(
            symbol=order.symbol,
            side=order.side,
            qty=order.qty,
            price=order.price,
            status="filled",
            created_at=datetime.utcnow()
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return {"order_id": row.id, "status": row.status}

    def cancel_order(self, order_id: str) -> bool:
        # Paper fill is immediate; nothing to cancel
        return False
PY
)"

new_file "services/trading/one_click.py" "$(cat <<'PY'
from sqlalchemy.orm import Session
from services.User_Trading_Record.broker_adapters.base import Order
from services.User_Trading_Record.broker_adapters.paper import PaperBroker

def one_click_trade(db: Session, symbol: str, side: str, qty: float, price: float) -> dict:
    broker = PaperBroker(db)
    return broker.place_order(Order(symbol=symbol, side=side, qty=qty, price=price))
PY
)"

new_file "services/trading/signal_trade.py" "$(cat <<'PY'
from sqlalchemy.orm import Session
from services.signals.engine import build_signal
from services.User_Trading_Record.one_click import one_click_trade

def trade_from_signal(db: Session, symbol: str, period_days: int, user_profile: str = "balanced", model: str = None, balance: float = 100000.0, risk_per_trade: float = 0.01):
    sig = build_signal(symbol, period_days, user_profile, model)
    if not sig or sig["recommendation"] not in ("Buy", "Sell"):
        return {"status": "no_trade", "reason": "Hold/No-Trade signal"}
    side = "BUY" if sig["recommendation"] == "Buy" else "SELL"
    # naive qty = balance / current_price (no leverage for paper)
    qty = max(balance / max(sig["current_price"], 1e-6), 1)
    return one_click_trade(db, symbol, side, qty, sig["current_price"])
PY
)"

# ---------- API routers ----------
new_file "api/routers/signals.py" "$(cat <<'PY'
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from schemas.signal import SignalIn, SignalOut
from services.signals.engine import build_signal
from storage.db import get_db
from storage.models import Base, engine

Base.metadata.create_all(bind=engine)
router = APIRouter(prefix="/signals", tags=["signals"])

@router.post("/", response_model=SignalOut)
def generate_signal(payload: SignalIn, db: Session = Depends(get_db)):
    sig = build_signal(payload.symbol, payload.period_days, payload.profile, payload.model)
    if not sig:
        raise HTTPException(status_code=400, detail="Could not build signal")
    return sig
PY
)"

new_file "api/routers/trades.py" "$(cat <<'PY'
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from schemas.trade import OrderIn, OrderOut
from services.User_Trading_Record.one_click import one_click_trade
from storage.db import get_db
from storage.models import Base, engine

Base.metadata.create_all(bind=engine)
router = APIRouter(prefix="/trades", tags=["trades"])

@router.post("/one-click", response_model=OrderOut)
def one_click(payload: OrderIn, db: Session = Depends(get_db)):
    res = one_click_trade(db, payload.symbol, payload.side, payload.qty, payload.price)
    return {"order_id": res["order_id"], "status": res["status"]}
PY
)"

new_file "api/routers/alerts.py" "$(cat <<'PY'
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from schemas.alert import AlertIn, AlertOut
from services.alerts.service import create_alert, list_alerts, deactivate_alert
from storage.db import get_db
from storage.models import Base, engine

Base.metadata.create_all(bind=engine)
router = APIRouter(prefix="/alerts", tags=["alerts"])

@router.post("/", response_model=AlertOut)
def create(payload: AlertIn, db: Session = Depends(get_db)):
    row = create_alert(db, payload.user_id, payload.symbol, payload.rule_type, payload.rule_value)
    return AlertOut(id=row.id, is_active=row.is_active)

@router.get("/", response_model=list[AlertOut])
def list_(user_id: str, db: Session = Depends(get_db)):
    rows = list_alerts(db, user_id)
    return [AlertOut(id=r.id, is_active=r.is_active) for r in rows]

@router.post("/{alert_id}/deactivate", response_model=AlertOut)
def deactivate(alert_id: int, db: Session = Depends(get_db)):
    ok = deactivate_alert(db, alert_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Alert not found")
    # Return final state
    from storage.models import AlertRule
    row = db.query(AlertRule).get(alert_id)
    return AlertOut(id=row.id, is_active=row.is_active)
PY
)"

echo "Done. New files added where missing."
echo "Next: add these routers to your FastAPI app and set STOXY_DB_URL if needed."
