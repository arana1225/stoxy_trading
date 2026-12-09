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
