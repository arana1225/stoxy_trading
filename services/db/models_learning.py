import datetime as dt
from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean
from services.db.database import Base


class PredictionLog(Base):
    __tablename__ = "prediction_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String, index=True, nullable=False)
    # e.g. "1d","5d","21d","63d"
    horizon = Column(String, index=True, nullable=False)

    # --- Core prediction fields ---
    # user-facing calibrated score
    confidence_score = Column(Float, nullable=False)
    # internal: raw ensemble probability
    raw_probability = Column(Float)
    predicted_direction = Column(String, nullable=False)   # "UP","DOWN","FLAT"
    expected_price = Column(Float)
    lower_price = Column(Float)
    upper_price = Column(Float)
    model = Column(String)
    as_of = Column(DateTime(timezone=True), index=True,
                   default=lambda: dt.datetime.now(dt.timezone.utc))

    # --- Optional personalization / analytics ---
    # e.g. "balanced", "aggressive"
    profile = Column(String, nullable=True)
    expected_pct = Column(Float, nullable=True)            # predicted % change
    direction_confidence = Column(
        Float, nullable=True)    # blended confidence (%)
    # e.g. "predict_api", "backtest"
    source = Column(String, nullable=True)
    # optional UUID for inference tracking
    session_id = Column(String, nullable=True)

    # --- Outcome fields (populated later when horizon matures) ---
    outcome_price = Column(Float)
    outcome_direction = Column(String)                     # "UP","DOWN","FLAT"
    realized_return = Column(Float)
    correct = Column(Boolean)
    evaluated_at = Column(DateTime(timezone=True))

    def __repr__(self):
        return (f"<PredictionLog(symbol={self.symbol}, horizon={self.horizon}, "
                f"dir={self.predicted_direction}, conf={self.confidence_score:.2f}, "
                f"as_of={self.as_of})>")
