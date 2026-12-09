from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import Path
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from services.auth.deps import UserClaims, get_current_user
from services.db.session import get_db
from services.User_Trading_Record.signal_trade import log_signal_trade
from services.User_Trading_Record.single_trade import log_single_trade
from services.User_Trading_Record.close_trade import close_trade
from services.User_Trading_Record.curated_picks import get_curated_picks

router = APIRouter()


@router.post("/trades/signal")
def create_signal_trade(
    symbol: str,
    entry_price: float,
    quantity: int,
    confidence: float,
    user: UserClaims = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return log_signal_trade(db, user.id, symbol, entry_price, quantity, confidence)


@router.post("/trades/pick")
def create_pick_trade(
    symbol: str,
    entry_price: float,
    quantity: int,
    confidence: float,
    user: UserClaims = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return log_single_trade(db, user.id, symbol, entry_price, quantity, confidence)


class CloseTradeRequest(BaseModel):
    exit_price: float = Field(..., gt=0, description="Final exit price")
    exit_reason: str = Field(..., min_length=1, description="Reason for exit")


@router.post("/trades/{trade_id}/close")
def close_user_trade(
    trade_id: int = Path(..., description="Trade ID"),
    body: CloseTradeRequest = ...,
    user: UserClaims = Depends(get_current_user),
):
    trade, error = close_trade(trade_id, body.exit_price, body.exit_reason)
    if error:
        raise HTTPException(status_code=400, detail=error)
    return {
        "success": True,
        "trade": {
            "id": trade.id,
            "symbol": trade.symbol,
            "entry_price": trade.entry_price,
            "exit_price": trade.exit_price,
            "exit_reason": trade.exit_reason,
            "origin": trade.origin,
            "status": trade.status,
            "confidence": trade.confidence,
        },
    }


@router.get("/trades/picks/curated")
def get_weekly_curated_picks(
    is_paid: bool = Query(False, description="Is the user on a paid plan?"),
    limit: int = Query(None, gt=0, le=50, description="Optional override for free picks limit"),
    user: UserClaims = Depends(get_current_user),
):
    picks = get_curated_picks(user_is_paid=is_paid, limit_override=limit)
    return {
        "count": len(picks),
        "picks": [
            {
                "id": p.id,
                "symbol": p.symbol,
                "entry_price": p.entry_price,
                "confidence": p.confidence,
                "origin": p.origin,
                "status": p.status,
            }
            for p in picks
        ],
    }
