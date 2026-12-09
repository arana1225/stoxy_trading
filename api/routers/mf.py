"""
Mutual-Fund Review router — P3.3

GET /mf/review    → SIP + holding underperformance review
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mf", tags=["mf"])


@router.get("/review")
def get_mf_review(
    user: UserClaims = Depends(get_current_user),
):
    """
    Fetch Coin MF holdings and SIPs, benchmark each fund, and flag underperformers.
    Returns a structured review with status per fund.
    """
    try:
        from services.mf.review import get_mf_review
        return get_mf_review(user.id)
    except Exception as exc:
        logger.error("get_mf_review failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))
