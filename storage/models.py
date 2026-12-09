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