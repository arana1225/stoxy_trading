"""
Daily Brief router — P2.4

GET /brief/today      → today's brief (tier-gated)
POST /brief/refresh   → force regenerate (Pro+ only)
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query

from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/brief", tags=["brief"])


@router.get("/today")
def get_today_brief(
    force_refresh: bool = Query(False),
    user: UserClaims = Depends(get_current_user),
):
    """
    Return today's holdings-aware Daily Brief (IST date).
    Free tier: teaser only.
    Pro / Pro+: full 4-section brief.
    """
    try:
        from services.brief.builder import get_daily_brief
        return get_daily_brief(user.id, tier=user.tier, force_refresh=force_refresh)
    except Exception as exc:
        logger.error("get_today_brief failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/refresh")
def refresh_brief(
    user: UserClaims = Depends(get_current_user),
):
    """Force-regenerate today's brief. Available to all tiers but rate-limited to once per hour."""
    try:
        from services.brief.builder import build_daily_brief, _format_response
        data = build_daily_brief(user.id)
        return _format_response(data, user.tier)
    except Exception as exc:
        logger.error("refresh_brief failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))
