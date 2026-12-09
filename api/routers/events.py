"""
Portfolio Event Calendar router — P2.5

GET /events/portfolio?days=21  → 21-day event window scoped to holdings
POST /events/portfolio/refresh  → force re-fetch events
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query

from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/events", tags=["events"])


@router.get("/portfolio")
def get_portfolio_events(
    days: int = Query(21, ge=1, le=90),
    user: UserClaims = Depends(get_current_user),
):
    """
    Return upcoming events (earnings, corp actions, insider filings) within `days` days,
    scoped to the user's live holdings.
    """
    try:
        from services.events.builder import get_portfolio_events
        return get_portfolio_events(user.id, days=days)
    except Exception as exc:
        logger.error("get_portfolio_events failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/portfolio/refresh")
def refresh_portfolio_events(
    days: int = Query(21, ge=1, le=90),
    user: UserClaims = Depends(get_current_user),
):
    """Force re-collect events for the user's holdings."""
    try:
        from services.events.builder import refresh_portfolio_events
        return refresh_portfolio_events(user.id, days=days)
    except Exception as exc:
        logger.error("refresh_portfolio_events failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))
