from sqlalchemy.orm import Session
from services.db.models import SingleTrade
from schemas.single_trade import TradeCreate, TradeResponse
from datetime import datetime

def create_trade(db: Session, trade: TradeCreate) -> TradeResponse:
    db_trade = SingleTrade(
        user_id=trade.user_id,
        symbol=trade.symbol,
        entry_price=trade.entry_price,
        quantity=trade.quantity,
        status="OPEN",
        created_at=datetime.utcnow(),
    )
    db.add(db_trade)
    db.commit()
    db.refresh(db_trade)
    return db_trade

def close_trade(db: Session, trade_id: int, exit_price: float):
    db_trade = db.query(SingleTrade).filter(SingleTrade.id == trade_id, SingleTrade.status == "OPEN").first()
    if not db_trade:
        return None

    db_trade.status = "CLOSED"
    db_trade.exit_price = exit_price
    db_trade.profit_loss = (exit_price - db_trade.entry_price) * db_trade.quantity
    db.commit()
    db.refresh(db_trade)
    return db_trade

def get_user_trades(db: Session, user_id: str):
    return db.query(SingleTrade).filter(SingleTrade.user_id == user_id).all()

def get_open_trades(db: Session):
    return db.query(SingleTrade).filter(SingleTrade.status == "OPEN").all()
