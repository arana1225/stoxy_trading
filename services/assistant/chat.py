"""
Chat Mode Entry Point — P1.8

Free-form Q&A on top of the assistant orchestrator.

Free trial gate:
  - Free tier users get FREE_TRIAL_LIMIT new sessions total.
  - Each new session (session_id is None on the POST) counts as one trial use.
  - Continuing an existing session (session_id supplied) never charges the trial.

$5/user/mo cost cap (heuristic):
  - If the user starts more than SESSION_MONTHLY_CAP sessions in the calendar month,
    switch to claude-haiku-4-5-20251001 for the rest of the month.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger("stoxy.assistant.chat")

_FREE_TRIAL_LIMIT = 3
_SESSION_MONTHLY_CAP = 50
_HAIKU_MODEL = "claude-haiku-4-5-20251001"
_HISTORY_WINDOW = 20  # max messages carried into each turn


def _count_total_sessions(user_id: str) -> int:
    try:
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession
        from sqlalchemy import func
        db = SessionLocal()
        try:
            n = db.query(func.count(AssistantSession.id)).filter_by(
                user_id=user_id, mode="chat"
            ).scalar()
        finally:
            db.close()
        return int(n or 0)
    except Exception as exc:
        logger.warning("_count_total_sessions failed: %s", exc)
        return 0


def _count_monthly_sessions(user_id: str) -> int:
    try:
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession
        from sqlalchemy import func
        month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        db = SessionLocal()
        try:
            n = db.query(func.count(AssistantSession.id)).filter(
                AssistantSession.user_id == user_id,
                AssistantSession.mode == "chat",
                AssistantSession.created_at >= month_start,
            ).scalar()
        finally:
            db.close()
        return int(n or 0)
    except Exception as exc:
        logger.warning("_count_monthly_sessions failed: %s", exc)
        return 0


def _load_history(session_id: str, user_id: str) -> list[dict]:
    """Load and return stored messages for an existing session."""
    try:
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession
        db = SessionLocal()
        try:
            row = db.query(AssistantSession).filter_by(
                id=session_id, user_id=user_id, mode="chat"
            ).first()
        finally:
            db.close()
        if row is None:
            return []
        msgs = json.loads(row.messages or "[]")
        return msgs if isinstance(msgs, list) else []
    except Exception as exc:
        logger.warning("_load_history(%s) failed: %s", session_id, exc)
        return []


def send_message(
    user_id: str,
    user_message: str,
    *,
    session_id: Optional[str] = None,
    tier: str = "free",
) -> dict:
    """
    Process one user message and return the assistant reply.

    Args:
        user_id:      Supabase user id.
        user_message: The raw user message text.
        session_id:   Existing session to continue. None = start new session.
        tier:         "free" | "pro" — from JWT claims (real check: P1.13).

    Returns:
        {
          reply: str,
          session_id: str | None,
          tool_calls_summary: list,
          tier_required: bool,
          required_tier: str | None,
          citations: list[str],
          factor_scores: dict | None,
          stock_snapshot: dict | None,         # Tailwinds/Headwinds card payload
          strategy_signals: list | None,      # deterministic strategy panel, polarity-locked
          reflection_prompts: list[str],
          response_type: str,
          coverage_level: dict | None,
          error_class: str | None,      # set only on fallback responses; None on clean answers
        }
    """
    from services.assistant.orchestrator import run_chat

    # ------------------------------------------------------------------
    # Free trial gate: only new sessions consume a trial slot
    # ------------------------------------------------------------------
    if tier == "free" and session_id is None:
        total = _count_total_sessions(user_id)
        if total >= _FREE_TRIAL_LIMIT:
            return {
                "tier_required": True,
                "required_tier": "pro",
                "reply": (
                    f"You've used all {_FREE_TRIAL_LIMIT} free-trial conversations. "
                    "Upgrade to Pro to continue chatting with Stoxy."
                ),
                "session_id": None,
                "tool_calls_summary": [],
            }

    # ------------------------------------------------------------------
    # Cost cap: fall back to Haiku for heavy monthly users
    # ------------------------------------------------------------------
    monthly = _count_monthly_sessions(user_id)
    model: Optional[str] = None
    if monthly >= _SESSION_MONTHLY_CAP:
        model = _HAIKU_MODEL
        logger.info("User %s: monthly session cap reached, using haiku fallback", user_id)

    # ------------------------------------------------------------------
    # Build conversation history
    # ------------------------------------------------------------------
    history: list[dict] = []
    if session_id:
        history = _load_history(session_id, user_id)
        if len(history) > _HISTORY_WINDOW:
            history = history[-_HISTORY_WINDOW:]

    history.append({"role": "user", "content": user_message})

    # ------------------------------------------------------------------
    # Run the orchestrator
    # ------------------------------------------------------------------
    result = run_chat(
        user_id,
        history,
        session_id=session_id,
        mode="chat",
        model=model,
        tier=tier,
    )

    return {
        "reply": result["reply"],
        "session_id": result["session_id"],
        "tool_calls_summary": result["tool_calls_summary"],
        "tier_required": False,
        "required_tier": None,
        # P1.8.11 extended fields
        "citations": result.get("citations", []),
        "factor_scores": result.get("factor_scores"),
        "stock_snapshot": result.get("stock_snapshot"),
        "strategy_signals": result.get("strategy_signals"),
        "key_metrics": result.get("key_metrics"),
        "comparison_panel": result.get("comparison_panel"),
        "reflection_prompts": result.get("reflection_prompts", []),
        "response_type": result.get("response_type", "answer"),
        "coverage_level": result.get("coverage_level"),
        "error_class": result.get("error_class"),
    }
