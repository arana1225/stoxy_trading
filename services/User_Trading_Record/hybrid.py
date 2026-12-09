"""
Hybrid logic for Single Trade:
- Free users: fixed 5 high-confidence picks per day
- Pro users: unlimited list of confident picks
"""

import datetime as dt
from sqlalchemy.orm import Session
from services.db.models import SingleTrade
from services.trading.single_trade_service import get_open_trades

# Placeholder: later you’ll fetch high-confidence picks from models
def get_confident_picks(db: Session, limit: int = None):
    trades = get_open_trades(db)
    if limit:
        return trades[:limit]
    return trades

def get_daily_picks(db: Session, user_type: str):
    """
    user_type: "free" or "pro"
    """
    today = dt.date.today()
    # Filter only today's trades
    today_trades = [
        t for t in get_confident_picks(db)
        if t.created_at.date() == today
    ]

    if user_type == "free":
        return today_trades[:5]  # 5 max for free
    else:
        return today_trades
