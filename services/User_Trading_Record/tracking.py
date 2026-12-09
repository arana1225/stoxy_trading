"""
Track Single Trade lifecycle:
- Update trades as CLOSED
- Calculate PnL for active/closed trades
"""

from sqlalchemy.orm import Session
from services.db.models import SingleTrade
from datetime import datetime

def close_trade(db: Session, trade_id: int, exit_price: float):
    trade = db.query(SingleTrade).filter(SingleTrade.id == trade_id).first()
    if not trade:
        return None
    trade.status = "CLOSED"
    trade.exit_price = exit_price
    trade.closed_at = datetime.utcnow()
    db.commit()
    db.refresh(trade)
    return trade

def compute_pnl(trade: SingleTrade, current_price: float | None = None):
    """
    PnL = (exit_price - entry_price) * qty (closed trades)
    or   (current_price - entry_price) * qty (open trades)
    """
    if trade.status == "CLOSED":
        return (trade.exit_price - trade.entry_price) * trade.quantity
    if current_price is None:
        return None
    return (current_price - trade.entry_price) * trade.quantity
