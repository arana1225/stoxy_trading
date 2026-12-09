"""
Rebalancing Copilot router — P3.2

POST /rebalance/analyze    → agentic rebalance analysis (NEVER executes)

Auth required. Never auto-executes any trade.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rebalance", tags=["rebalance"])


class RebalanceRequest(BaseModel):
    target_weights: Optional[dict] = None   # {symbol: pct_float}, optional
    max_drift_pct: float = 5.0


@router.post("/analyze")
def analyze_rebalance(
    req: RebalanceRequest,
    user: UserClaims = Depends(get_current_user),
):
    """
    Agentic rebalance analysis scoped to the user's holdings.

    Returns proposed changes + Kite basket deep-link for MANUAL execution.
    NEVER auto-executes any order.
    """
    try:
        from services.assistant.rebalance import analyze_rebalance
        return analyze_rebalance(
            user.id,
            target_weights=req.target_weights,
            max_drift_pct=req.max_drift_pct,
        )
    except Exception as exc:
        logger.error("analyze_rebalance failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))
