from typing import Optional, Tuple
from services.db import models, db_session

CLOSEABLE_STATUSES = {"OPEN", "ACTIVE", "PENDING"}

def close_trade(trade_id: int, exit_price: float, exit_reason: str) -> Tuple[Optional[models.UserTrade], Optional[str]]:
    if exit_price is None or exit_price <= 0:
        return None, "exit_price must be > 0"
    if not exit_reason or not exit_reason.strip():
        return None, "exit_reason is required"

    trade = db_session.query(models.UserTrade).filter(models.UserTrade.id == trade_id).first()
    if not trade:
        return None, "Trade not found"

    if (trade.status or "").upper() == "CLOSED":
        return None, "Trade already closed"

    if (trade.status or "OPEN").upper() not in CLOSEABLE_STATUSES:
        return None, f"Trade not in closeable status: {trade.status}"

    trade.exit_price = exit_price
    trade.exit_reason = exit_reason.strip()
    trade.status = "CLOSED"
    db_session.commit()
    db_session.refresh(trade)
    return trade, None
