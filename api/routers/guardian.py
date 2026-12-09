"""
Guardian API — P2.1

Routes:
  GET  /guardian/events               list recent guardian events for the user
  GET  /guardian/events/{event_id}    single event detail
  POST /guardian/events/{event_id}/ack acknowledge an event
  GET  /guardian/settings             load sensitivity settings
  PUT  /guardian/settings             update sensitivity settings
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

logger = logging.getLogger("stoxy.api.guardian")
router = APIRouter(prefix="/guardian", tags=["guardian"])

_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _get_user(request: Request) -> Any:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

@router.get("/events")
def list_events(request: Request, limit: int = 50, unread_only: bool = False):
    user = _get_user(request)
    conn = _get_conn()
    try:
        query = (
            "SELECT id, rule_name, severity, intervention_message, "
            "acknowledged, push_sent, created_at "
            "FROM guardian_events WHERE user_id = ?"
        )
        params: list = [user.id]
        if unread_only:
            query += " AND acknowledged = 0"
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()
    finally:
        conn.close()

    return {
        "events": [dict(r) for r in rows],
        "count": len(rows),
    }


@router.get("/events/{event_id}")
def get_event(event_id: str, request: Request):
    user = _get_user(request)
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM guardian_events WHERE id = ? AND user_id = ?",
            (event_id, user.id),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="Event not found")
    data = dict(row)
    if data.get("trade_payload"):
        try:
            data["trade_payload"] = json.loads(data["trade_payload"])
        except Exception:
            pass
    return data


@router.post("/events/{event_id}/ack")
def ack_event(event_id: str, request: Request):
    user = _get_user(request)
    conn = _get_conn()
    try:
        result = conn.execute(
            "UPDATE guardian_events SET acknowledged = 1 WHERE id = ? AND user_id = ?",
            (event_id, user.id),
        )
        conn.commit()
        updated = result.rowcount
    finally:
        conn.close()
    if not updated:
        raise HTTPException(status_code=404, detail="Event not found")
    return {"acknowledged": True}


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

class GuardianSettingsUpdate(BaseModel):
    revenge_trade_window_minutes: Optional[int] = Field(None, ge=15, le=480)
    oversize_threshold_pct: Optional[float] = Field(None, ge=10.0, le=80.0)
    concentration_threshold_pct: Optional[float] = Field(None, ge=15.0, le=80.0)
    enabled: Optional[bool] = None


@router.get("/settings")
def get_settings(request: Request):
    user = _get_user(request)
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM guardian_settings WHERE user_id = ?", (user.id,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return {
            "user_id": user.id,
            "revenge_trade_window_minutes": 120,
            "oversize_threshold_pct": 30.0,
            "concentration_threshold_pct": 40.0,
            "enabled": True,
        }
    return dict(row)


@router.put("/settings")
def update_settings(body: GuardianSettingsUpdate, request: Request):
    user = _get_user(request)
    now = datetime.now(timezone.utc).isoformat()
    conn = _get_conn()
    try:
        conn.execute(
            """
            INSERT INTO guardian_settings
                (user_id, revenge_trade_window_minutes, oversize_threshold_pct,
                 concentration_threshold_pct, enabled, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                revenge_trade_window_minutes = COALESCE(excluded.revenge_trade_window_minutes, revenge_trade_window_minutes),
                oversize_threshold_pct = COALESCE(excluded.oversize_threshold_pct, oversize_threshold_pct),
                concentration_threshold_pct = COALESCE(excluded.concentration_threshold_pct, concentration_threshold_pct),
                enabled = COALESCE(excluded.enabled, enabled),
                updated_at = excluded.updated_at
            """,
            (
                user.id,
                body.revenge_trade_window_minutes,
                body.oversize_threshold_pct,
                body.concentration_threshold_pct,
                1 if body.enabled else 0 if body.enabled is not None else None,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"updated": True}
