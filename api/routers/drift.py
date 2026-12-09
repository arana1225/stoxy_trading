"""
Thesis-Drift Detector router — P3.4

GET  /drift/alerts       → drift alerts for user's holdings
POST /drift/alerts/{id}/ack  → acknowledge an alert
POST /drift/alerts/refresh   → force refresh
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/drift", tags=["drift"])


@router.get("/alerts")
def get_drift_alerts(
    force_refresh: bool = False,
    user: UserClaims = Depends(get_current_user),
):
    try:
        from services.drift.detector import get_drift_alerts
        return get_drift_alerts(user.id, force_refresh=force_refresh)
    except Exception as exc:
        logger.error("get_drift_alerts failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/alerts/{alert_id}/ack")
def ack_drift_alert(
    alert_id: int,
    user: UserClaims = Depends(get_current_user),
):
    try:
        from services.drift.detector import ack_drift_alert
        success = ack_drift_alert(user.id, alert_id)
        return {"acknowledged": success}
    except Exception as exc:
        logger.error("ack_drift_alert failed user_id=%s alert_id=%s: %s", user.id, alert_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/alerts/refresh")
def refresh_drift_alerts(
    user: UserClaims = Depends(get_current_user),
):
    try:
        from services.drift.detector import get_drift_alerts
        return get_drift_alerts(user.id, force_refresh=True)
    except Exception as exc:
        logger.error("refresh_drift_alerts failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))
