"""
Chat API — P1.8.11 (updated)

POST  /chat                    → {reply, session_id, tool_calls_summary[], tier_required,
                                   citations[], factor_scores, reflection_prompts[],
                                   response_type, coverage_level, error_class}
GET   /chat/sessions           → {sessions: [{session_id, preview, created_at}]}
GET   /chat/sessions/{id}      → {session_id, messages, tool_calls_summary, created_at, updated_at}

user_id is always derived from the verified JWT (request.state.user.id).
The optional ?tier= param is a placeholder; real tier checking moves to JWT claims in P1.13.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

logger = logging.getLogger("stoxy.routers.chat")

router = APIRouter(prefix="/chat", tags=["chat"])


def _user_id(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user.id


# ---------------------------------------------------------------------------
# Request model
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    tier: str = "free"  # placeholder — P1.13 reads from JWT claims
    user_tickers: list[str] = []  # client hint for retrieval boost (optional)


class RenameSessionRequest(BaseModel):
    title: str


_MAX_TITLE_LEN = 200


# ---------------------------------------------------------------------------
# POST /chat
# ---------------------------------------------------------------------------

@router.post("")
def post_chat(body: ChatRequest, request: Request):
    """
    Send a message and get a reply from the Stoxy assistant.

    Continues an existing session if session_id is supplied.
    A new session is started otherwise (counts against the free trial).
    Tier is read from the verified JWT (app_metadata.tier); body.tier is a
    client-side hint and is only used as a fallback for unauthenticated requests.
    """
    user_id = _user_id(request)
    # Prefer tier from verified JWT claims; fall back to body param
    jwt_user = getattr(request.state, "user", None)
    tier = getattr(jwt_user, "tier", None) or body.tier
    from services.assistant.chat import send_message
    return send_message(
        user_id,
        body.message,
        session_id=body.session_id,
        tier=tier,
    )


# ---------------------------------------------------------------------------
# GET /chat/sessions
# ---------------------------------------------------------------------------

@router.get("/sessions")
def list_sessions(request: Request):
    """List the current user's chat sessions, newest first (max 50).

    Reads via SessionLocal (honours DATABASE_URL) — the SAME store _persist_session
    writes to. Must NOT hardcode a SQLite connection, or reads and writes diverge
    when DATABASE_URL points at Postgres.
    """
    user_id = _user_id(request)
    try:
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession
        db = SessionLocal()
        try:
            rows = (
                db.query(AssistantSession)
                .filter_by(user_id=user_id, mode="chat")
                .order_by(AssistantSession.created_at.desc())
                .limit(50)
                .all()
            )
            # Materialise before the session closes (avoid detached-instance access).
            data = [(r.id, r.title, r.messages, r.created_at) for r in rows]
        finally:
            db.close()
    except Exception as exc:
        logger.error("list_sessions failed for %s: %s", user_id, exc)
        raise HTTPException(status_code=500, detail="Failed to list sessions")

    sessions = []
    for sid, title, messages_json, created_at in data:
        msgs: list = []
        try:
            msgs = json.loads(messages_json or "[]")
        except Exception:
            pass
        preview = ""
        for m in msgs:
            if isinstance(m, dict) and m.get("role") == "user":
                content = m.get("content") or ""
                preview = content[:80] + ("…" if len(content) > 80 else "")
                break
        sessions.append({
            "session_id": sid,
            "title": title,  # user-set name; None ⇒ UI falls back to preview
            "preview": preview,
            "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
        })

    return {"sessions": sessions}


# ---------------------------------------------------------------------------
# GET /chat/sessions/{session_id}
# ---------------------------------------------------------------------------

@router.get("/sessions/{session_id}")
def get_session(session_id: str, request: Request):
    """Retrieve the full message history and tool-call log for a session.

    Reads via SessionLocal (same store as the writes) — see list_sessions.
    """
    user_id = _user_id(request)
    try:
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession
        db = SessionLocal()
        try:
            row = (
                db.query(AssistantSession)
                .filter_by(id=session_id, user_id=user_id, mode="chat")
                .first()
            )
            data = None if row is None else (row.messages, row.tool_calls, row.created_at, row.updated_at)
        finally:
            db.close()
    except Exception as exc:
        logger.error("get_session(%s) failed: %s", session_id, exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve session")

    if data is None:
        raise HTTPException(status_code=404, detail="Session not found")

    messages_json, tool_calls_json, created_at, updated_at = data
    messages = []
    tool_calls_summary = []
    try:
        messages = json.loads(messages_json or "[]")
        tool_calls_summary = json.loads(tool_calls_json or "[]")
    except Exception:
        pass

    return {
        "session_id": session_id,
        "messages": messages,
        "tool_calls_summary": tool_calls_summary,
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
        "updated_at": updated_at.isoformat() if hasattr(updated_at, "isoformat") else updated_at,
    }


# ---------------------------------------------------------------------------
# PATCH /chat/sessions/{session_id}  — rename
# ---------------------------------------------------------------------------

@router.patch("/sessions/{session_id}")
def rename_session(session_id: str, body: RenameSessionRequest, request: Request):
    """Rename a chat session (Claude/ChatGPT-style). Ownership-scoped.

    Trims the title and caps it at 200 chars. Empty/whitespace-only titles are
    rejected (400). Writes via SessionLocal — the same store list/get read from.
    """
    user_id = _user_id(request)
    title = (body.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title cannot be empty")
    title = title[:_MAX_TITLE_LEN]

    try:
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession
        db = SessionLocal()
        try:
            row = (
                db.query(AssistantSession)
                .filter_by(id=session_id, user_id=user_id, mode="chat")
                .first()
            )
            if row is None:
                raise HTTPException(status_code=404, detail="Session not found")
            row.title = title
            db.commit()
        finally:
            db.close()
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("rename_session(%s) failed: %s", session_id, exc)
        raise HTTPException(status_code=500, detail="Failed to rename session")

    return {"session_id": session_id, "title": title}


# ---------------------------------------------------------------------------
# DELETE /chat/sessions/{session_id}
# ---------------------------------------------------------------------------

@router.delete("/sessions/{session_id}")
def delete_session(session_id: str, request: Request):
    """Delete a chat session. Ownership-scoped; 404 if not found for this user.

    Hard delete — the conversation and its stored messages are removed. Writes
    via SessionLocal (same store as the reads).
    """
    user_id = _user_id(request)
    try:
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession
        db = SessionLocal()
        try:
            row = (
                db.query(AssistantSession)
                .filter_by(id=session_id, user_id=user_id, mode="chat")
                .first()
            )
            if row is None:
                raise HTTPException(status_code=404, detail="Session not found")
            db.delete(row)
            db.commit()
        finally:
            db.close()
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("delete_session(%s) failed: %s", session_id, exc)
        raise HTTPException(status_code=500, detail="Failed to delete session")

    return {"deleted": True, "session_id": session_id}
