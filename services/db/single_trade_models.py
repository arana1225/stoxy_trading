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
