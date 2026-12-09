"""
Coach API — P1.10

POST /coach/session                → 200 {session_id, first_response}
    body: {decision_type, symbol, quantity?}

POST /coach/session/{id}/respond   → 200 {response, complete, journal_id?}
    body: {user_message, reason_tags?: string[]}

user_id is always derived from the verified JWT (request.state.user.id).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, field_validator

logger = logging.getLogger("stoxy.routers.coach")

router = APIRouter(prefix="/coach", tags=["coach"])


def _user_id(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user.id


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class StartSessionRequest(BaseModel):
    decision_type: str = "buy"
    symbol: str
    quantity: int | None = None

    @field_validator("decision_type")
    @classmethod
    def valid_decision_type(cls, v: str) -> str:
        v = v.lower()
        if v not in ("buy", "sell", "hold"):
            raise ValueError("decision_type must be buy, sell, or hold")
        return v

    @field_validator("symbol")
    @classmethod
    def upper_symbol(cls, v: str) -> str:
        return v.strip().upper()


class RespondRequest(BaseModel):
    user_message: str
    reason_tags: list[str] | None = None


# ---------------------------------------------------------------------------
# POST /coach/session
# ---------------------------------------------------------------------------

@router.post("/session")
def start_session(body: StartSessionRequest, request: Request):
    """
    Start a new coaching session for a buy/sell/hold decision.

    The coach gathers entry context (entry-score, position sizing, behavioral
    fingerprint) and opens a Socratic dialogue.
    """
    user_id = _user_id(request)
    if not body.symbol:
        raise HTTPException(status_code=422, detail="symbol is required")

    try:
        from services.assistant.coach import start_session as _start
        result = _start(
            user_id=user_id,
            decision_type=body.decision_type,
            symbol=body.symbol,
            quantity=body.quantity,
        )
    except Exception as exc:
        logger.error("coach.start_session(%s, %s) failed: %s", user_id, body.symbol, exc)
        raise HTTPException(status_code=500, detail="Failed to start coaching session")

    return result


# ---------------------------------------------------------------------------
# POST /coach/session/{session_id}/respond
# ---------------------------------------------------------------------------

@router.post("/session/{session_id}/respond")
def respond(session_id: str, body: RespondRequest, request: Request):
    """
    Continue an existing coaching session with the user's message.

    When the coach has collected the user's reason, it returns complete=True
    and a journal_id pointing to the newly created decision_journal row.
    """
    user_id = _user_id(request)
    if not body.user_message.strip():
        raise HTTPException(status_code=422, detail="user_message must not be empty")

    try:
        from services.assistant.coach import respond as _respond
        result = _respond(
            user_id=user_id,
            session_id=session_id,
            user_message=body.user_message.strip(),
            reason_tags=body.reason_tags,
        )
    except Exception as exc:
        logger.error("coach.respond(%s, %s) failed: %s", user_id, session_id, exc)
        raise HTTPException(status_code=500, detail="Failed to continue coaching session")

    return result
