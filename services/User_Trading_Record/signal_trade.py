from sqlalchemy.orm import Session
from services.db.models import UserTrade

def log_signal_trade(db: Session, user_id: str, symbol: str, entry_price: float, quantity: int, confidence: float):
    trade = UserTrade(
        user_id=user_id,
        symbol=symbol,
        entry_price=entry_price,
        quantity=quantity,
        confidence_score=confidence,
        origin="SIGNAL"
    )
    db.add(trade)
    db.commit()
    db.refresh(trade)
    return trade
