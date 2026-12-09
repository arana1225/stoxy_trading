"""
Decision Journal API — P1.11

GET  /journal                        → {entries: [], count: int}
GET  /journal/scorecard              → {examined, impulse, delta, note}
GET  /journal/{id}                   → single journal entry
POST /journal/{id}/revisit           → start thesis revisit session → {session_id, first_response}
POST /journal/{id}/revisit/respond   → continue revisit → {response, session_id}
POST /journal/evaluate               → run the maturity evaluator (internal / cron)

user_id is always from request.state.user.id (Supabase JWT).
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

logger = logging.getLogger("stoxy.routers.journal")

router = APIRouter(prefix="/journal", tags=["journal"])


def _user_id(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user.id


# ---------------------------------------------------------------------------
# GET /journal
# ---------------------------------------------------------------------------

@router.get("")
def list_journal(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    symbol: str | None = Query(None),
    decision_type: str | None = Query(None),
):
    """List the authenticated user's decision journal entries, newest first."""
    user_id = _user_id(request)
    from services.journal.store import get_entries
    entries, total = get_entries(
        user_id,
        limit=limit,
        offset=offset,
        symbol=symbol,
        decision_type=decision_type,
    )
    return {"entries": entries, "count": total, "limit": limit, "offset": offset}


# ---------------------------------------------------------------------------
# GET /journal/scorecard
# ---------------------------------------------------------------------------

@router.get("/scorecard")
def get_scorecard(request: Request):
    """
    Return the examined-vs-impulse impact scorecard for the authenticated user.

    examined  = decisions walked through the Decision Coach
    impulse   = trades executed directly (captured via Kite postback)
    delta     = examined.avg_pct - impulse.avg_pct
    """
    user_id = _user_id(request)
    from services.journal.scorecard import compute_scorecard
    return compute_scorecard(user_id)


# ---------------------------------------------------------------------------
# GET /journal/{journal_id}
# ---------------------------------------------------------------------------

@router.get("/{journal_id}")
def get_journal_entry(journal_id: str, request: Request):
    """Retrieve a single decision journal entry."""
    user_id = _user_id(request)
    from services.journal.store import get_entry
    entry = get_entry(user_id, journal_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    return entry


# ---------------------------------------------------------------------------
# POST /journal/{journal_id}/revisit
# ---------------------------------------------------------------------------

_REVISIT_SYSTEM_TEMPLATE = """\
You are Stoxy's Thesis Revisit guide — a structured reflection tool that helps users \
revisit and re-examine an investment decision they recorded in the past.

ORIGINAL DECISION:
  Type:     {decision_type}
  Symbol:   {symbol}
  Quantity: {quantity}
  Recorded: {created_at}
  Reason stated at the time: {stated_reason}
  Reason tags: {reason_tags}

OUTCOME (if available):
  {outcome_block}

YOUR ROLE:
1. Remind the user of their original thesis in a neutral, factual way — no judgement.
2. Ask ONE question at a time: Is the thesis still intact? What has changed? \
Was the reasoning based on something that turned out to be different?
3. Help the user build a reflective narrative — this is about learning, not blame.
4. Reflect patterns back as neutral observations; never as failures.

RULES:
- Never use prescriptive language: do not say "buy", "sell", "add", "you should", \
"I recommend".
- Never frame an outcome as a success or failure to be celebrated or regretted — \
it is data.
- Ask only ONE question per turn.
- A one-sentence disclaimer is appended automatically. Do not add your own.
"""


def _build_revisit_system(entry: dict) -> str:
    decision_type = entry.get("decision_type", "buy")
    symbol = entry.get("symbol", "UNKNOWN")
    quantity = entry.get("quantity") or "unknown"
    created_at = (entry.get("created_at") or "")[:10]  # date only
    stated_reason = entry.get("stated_reason") or "Not stated"
    reason_tags = entry.get("reason_tags") or []
    tags_str = ", ".join(reason_tags) if isinstance(reason_tags, list) else str(reason_tags)

    outcome_pct = entry.get("outcome_pct")
    realized_pnl = entry.get("realized_pnl")
    evaluated_at = (entry.get("outcome_evaluated_at") or "")[:10]

    if outcome_pct is not None:
        sign = "+" if outcome_pct >= 0 else ""
        outcome_block = (
            f"Return since decision: {sign}{outcome_pct:.2f}%"
            + (f"  |  P&L: ₹{realized_pnl:,.0f}" if realized_pnl is not None else "")
            + (f"  (evaluated {evaluated_at})" if evaluated_at else "")
        )
    else:
        outcome_block = "Outcome not yet evaluated (trade has not matured)."

    return _REVISIT_SYSTEM_TEMPLATE.format(
        decision_type=decision_type.capitalize(),
        symbol=symbol,
        quantity=quantity,
        created_at=created_at,
        stated_reason=stated_reason,
        reason_tags=tags_str or "None",
        outcome_block=outcome_block,
    )


def _make_revisit_opener(entry: dict) -> str:
    symbol = entry.get("symbol", "UNKNOWN")
    decision_type = entry.get("decision_type", "buy")
    created_at = (entry.get("created_at") or "")[:10]
    return (
        f"REVISIT_INTENT: {decision_type}|{symbol}|{created_at}"
    )


@router.post("/{journal_id}/revisit")
def start_revisit(journal_id: str, request: Request):
    """
    Start a thesis revisit session for a journal entry.

    Returns {session_id, first_response} — the same shape as POST /coach/session.
    Further turns are sent via POST /journal/{id}/revisit/respond.
    """
    user_id = _user_id(request)

    from services.journal.store import get_entry
    entry = get_entry(user_id, journal_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Journal entry not found")

    system_prompt = _build_revisit_system(entry)
    opener = _make_revisit_opener(entry)

    from services.assistant.orchestrator import run_chat
    try:
        result = run_chat(
            user_id,
            [{"role": "user", "content": opener}],
            mode="revisit",
            system=system_prompt,
        )
    except Exception as exc:
        logger.error("start_revisit(%s) failed: %s", journal_id, exc)
        raise HTTPException(status_code=500, detail="Failed to start revisit session")

    reply = result["reply"].strip()
    return {
        "session_id": result["session_id"],
        "first_response": reply,
        "journal_id": journal_id,
    }


# ---------------------------------------------------------------------------
# POST /journal/{journal_id}/revisit/respond
# ---------------------------------------------------------------------------

class RevisitRespondRequest(BaseModel):
    session_id: str
    user_message: str


@router.post("/{journal_id}/revisit/respond")
def continue_revisit(journal_id: str, body: RevisitRespondRequest, request: Request):
    """
    Continue an active thesis revisit session.

    Returns {response, session_id}.
    """
    user_id = _user_id(request)

    from services.journal.store import get_entry
    entry = get_entry(user_id, journal_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Journal entry not found")

    system_prompt = _build_revisit_system(entry)

    import json
    import sqlite3
    _DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"

    # Load existing session messages
    try:
        conn = sqlite3.connect(str(_DB_PATH))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            row = conn.execute(
                "SELECT messages FROM assistant_sessions WHERE id = ? AND user_id = ? AND mode = 'revisit'",
                (body.session_id, user_id),
            ).fetchone()
        finally:
            conn.close()
    except Exception as exc:
        logger.error("continue_revisit load_session failed: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to load session")

    if row is None:
        raise HTTPException(status_code=404, detail="Revisit session not found")

    stored: list = []
    try:
        stored = json.loads(row["messages"] or "[]")
    except Exception:
        pass

    history = list(stored)
    history.append({"role": "user", "content": body.user_message})

    from services.assistant.orchestrator import run_chat
    try:
        result = run_chat(
            user_id,
            history,
            session_id=body.session_id,
            mode="revisit",
            system=system_prompt,
        )
    except Exception as exc:
        logger.error("continue_revisit(%s) failed: %s", body.session_id, exc)
        raise HTTPException(status_code=500, detail="Failed to continue revisit session")

    return {
        "response": result["reply"].strip(),
        "session_id": result["session_id"],
    }


# ---------------------------------------------------------------------------
# POST /journal/evaluate
# ---------------------------------------------------------------------------

@router.post("/evaluate")
def run_evaluator(request: Request, maturity_days: int = Query(21)):
    """
    Trigger the outcome evaluator for matured decisions.

    Fills realized_pnl and outcome_pct on journal rows older than maturity_days.
    Intended for internal/cron use.
    """
    _user_id(request)  # require auth; the job processes the requesting user's rows only
    user_id = _user_id(request)
    from services.journal.evaluator import evaluate_matured_decisions
    result = evaluate_matured_decisions(user_id=user_id, maturity_days=maturity_days)
    return result
