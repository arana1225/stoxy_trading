"""
Decision Coach — P1.10 / P1.5.1

Structured Socratic decision flow built on top of the assistant orchestrator.
Handles buy, hold, and sell (P1.5.1) decision types.

Entry points:
  start_session(user_id, decision_type, symbol, quantity)
      → {session_id, first_response} for buy/hold
      → {session_id, first_response, sell_context} for sell

  respond(user_id, session_id, user_message)
      → {response, complete: bool, journal_id: str | None}

Flow:
  1. start_session gathers entry context (score_entry + size_for_user + classify),
     builds a context-enriched system prompt, sends the initial intent message,
     and returns the coach's first response (context summary + opening question).
     For sell: also gathers original thesis, LTCG hint, and disposition check.
  2. respond continues the conversation.  When the LLM appends [COACH_COMPLETE]
     to its reply, the coach session closes: the sentinel is stripped, a
     decision_journal row is written, and complete=True is returned.

Compliance rules (enforced both here and in the system prompt):
  - Never prescribes "buy", "sell", "invest", etc. — purely Socratic.
  - All numeric claims must trace to the pre-gathered context block.
  - output_guard imperative filter runs on every reply (via run_chat).
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger("stoxy.assistant.coach")

_COACH_COMPLETE_TOKEN = "[COACH_COMPLETE]"
_HISTORY_WINDOW = 20
    return conn


# ---------------------------------------------------------------------------
# Context gathering
# ---------------------------------------------------------------------------

def _gather_context(
    user_id: str,
    symbol: str,
    quantity: Optional[int],
) -> Dict[str, Any]:
    """Fetch entry score, sizing, and behavioral model — all degrade gracefully."""
    entry: Dict[str, Any] = {}
    sizing: Dict[str, Any] = {}
    behavioral: Dict[str, Any] = {"status": "insufficient_data"}

    try:
        from services.assistant.entry_score import score_entry
        entry = score_entry(symbol) or {}
    except Exception as exc:
        logger.warning("score_entry(%s) failed: %s", symbol, exc)
        entry = {"status": "no_data"}

    try:
        from services.risk.position_sizer import size_for_user
        sizing = size_for_user(user_id, symbol, quantity or 0) or {}
    except Exception as exc:
        logger.warning("size_for_user(%s) failed: %s", symbol, exc)
        sizing = {"method": "no_trade", "note": "sizing unavailable"}

    try:
        from services.mirror.behavioral_clf import classify
        behavioral = classify(user_id, persist=False) or {}
    except Exception as exc:
        logger.debug("behavioral classify(%s) failed: %s", user_id, exc)

    return {"entry": entry, "sizing": sizing, "behavioral": behavioral}


def _build_context_block(
    context: Dict[str, Any],
    decision_type: str,
    symbol: str,
    quantity: Optional[int],
) -> str:
    """Build the human-readable context block for the system prompt."""
    entry = context.get("entry", {})
    sizing = context.get("sizing", {})
    behavioral = context.get("behavioral", {})

    lines: list[str] = [
        f"Symbol: {symbol}",
        f"Decision: {decision_type.capitalize()} {quantity or '?'} share(s)",
        "",
        "ENTRY CONTEXT:",
    ]

    if entry.get("status") == "no_data":
        lines.append("  No feature data available for this symbol.")
    else:
        if entry.get("price") is not None:
            lines.append(f"  Current price: ₹{entry['price']:,.2f}")
        if entry.get("price_52w_range_pct") is not None:
            lines.append(f"  52-week range percentile: {entry['price_52w_range_pct']:.0f}th")
        if entry.get("price_vs_sma200_pct") is not None:
            sign = "+" if entry["price_vs_sma200_pct"] >= 0 else ""
            lines.append(f"  Price vs 200-day SMA: {sign}{entry['price_vs_sma200_pct']:.1f}%")
        if entry.get("rsi_14") is not None:
            lines.append(f"  RSI-14: {entry['rsi_14']:.0f} ({entry.get('rsi_label', 'n/a')})")
        if entry.get("atr_pct_of_price") is not None:
            lines.append(f"  Daily range (ATR): {entry['atr_pct_of_price']:.1f}% of price")
        lines.append(f"  Market regime: {entry.get('regime', 'UNKNOWN')}")
        sa = entry.get("strategy_agreement") or {}
        if sa.get("total_strategies", 0) > 0:
            lines.append(
                f"  Strategy consensus: {sa.get('buy_count', 0)} aligned, "
                f"{sa.get('sell_count', 0)} opposing, {sa.get('neutral_count', 0)} neutral "
                f"({sa['total_strategies']} strategies) — {entry.get('consensus', 'n/a')}"
            )
        if entry.get("data_freshness"):
            lines.append(f"  Data as of: {entry['data_freshness']}")

    lines += ["", "POSITION SIZING:"]
    if sizing.get("method") == "no_trade":
        lines.append(f"  Unable to compute vol-matched size: {sizing.get('note', 'insufficient data')}")
    else:
        qty = sizing.get("vol_matched_qty", 0)
        lines.append(f"  Vol-matched quantity: {qty} share(s)")
        if quantity and qty > 0 and quantity != qty:
            ratio = quantity / qty
            lines.append(f"  Your intended quantity: {quantity} shares ({ratio:.1f}× the vol-matched size)")
        elif quantity and qty == 0:
            lines.append(f"  Your intended quantity: {quantity} shares")
        rc = sizing.get("risk_contribution_pct")
        if rc is not None:
            lines.append(f"  Risk contribution: {rc:.1f}% of portfolio daily vol")
        note = sizing.get("note") or ""
        if note:
            lines.append(f"  Note: {note}")
        ivvm = sizing.get("intended_vs_vol_matched") or ""
        if ivvm:
            lines.append(f"  Sizing verdict: {ivvm}")

    lines += ["", "BEHAVIORAL CONTEXT:"]
    bstatus = behavioral.get("status", "")
    if bstatus in ("insufficient_data", "not_available") or not behavioral.get("archetype"):
        lines.append("  Insufficient trade history for behavioral analysis (need ≥12 trades).")
    else:
        archetype = behavioral.get("archetype", "balanced")
        lines.append(f"  Behavioral archetype: {archetype}")
        patterns = behavioral.get("patterns") or []
        relevant = [
            p for p in patterns
            if p.get("score", 0) >= 0.40 and p.get("confidence") != "insufficient"
        ]
        if relevant:
            lines.append("  Relevant patterns (score ≥ 0.40):")
            for p in relevant[:3]:
                lines.append(
                    f"    - {p['name']}: score={p['score']:.2f}, "
                    f"confidence={p['confidence']}, "
                    f"based on {p.get('evidence_count', '?')} trades"
                )
        else:
            lines.append("  No dominant behavioral patterns detected.")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Sell-side context (P1.5.1)
# ---------------------------------------------------------------------------

_LTCG_THRESHOLD_DAYS = 365  # 1 year for listed equity in India


def _gather_sell_context(user_id: str, symbol: str) -> Dict[str, Any]:
    """Fetch sell-specific context: original thesis, LTCG days, disposition nudge."""
    result: Dict[str, Any] = {
        "original_thesis": None,
        "original_buy_date": None,
        "ltcg_days_held": None,
        "ltcg_days_to_eligibility": None,
        "ltcg_status": "unknown",
        "disposition_nudge": False,
        "disposition_score": None,
    }

    # 1. Original buy thesis from decision_journal
    try:
        from services.db.session import SessionLocal
        from sqlalchemy import text
        db = SessionLocal()
        try:
            row = db.execute(
                text("""
                SELECT stated_reason, created_at
                FROM decision_journal
                WHERE user_id = :uid AND symbol = :sym AND decision_type = 'buy'
                  AND examined_with_stoxy = 1
                ORDER BY created_at DESC LIMIT 1
                """),
                {"uid": user_id, "sym": symbol.upper()},
            ).fetchone()
        finally:
            db.close()
        if row:
            result["original_thesis"] = row[0]
            result["original_buy_date"] = row[1]
    except Exception as exc:
        logger.debug("sell_context: thesis lookup failed: %s", exc)

    # 2. LTCG hint via lightweight FIFO over user_trade_history
    try:
        from services.db.session import SessionLocal
        from sqlalchemy import text
        db = SessionLocal()
        try:
            buys = db.execute(
                text("SELECT trade_ts, quantity FROM user_trade_history "
                     "WHERE user_id = :uid AND symbol = :sym AND side = 'BUY' ORDER BY trade_ts ASC"),
                {"uid": user_id, "sym": symbol.upper()},
            ).fetchall()
            sells = db.execute(
                text("SELECT quantity FROM user_trade_history "
                     "WHERE user_id = :uid AND symbol = :sym AND side = 'SELL'"),
                {"uid": user_id, "sym": symbol.upper()},
            ).fetchall()
        finally:
            db.close()

        sell_qty_remaining = sum(r.quantity for r in sells)
        oldest_open_ts: Optional[str] = None
        for buy in buys:
            qty = buy.quantity
            if sell_qty_remaining >= qty:
                sell_qty_remaining -= qty
                continue
            oldest_open_ts = buy.trade_ts
            break

        if oldest_open_ts:
            try:
                buy_date = datetime.fromisoformat(oldest_open_ts).date()
            except ValueError:
                buy_date = datetime.strptime(oldest_open_ts[:10], "%Y-%m-%d").date()
            days_held = (date.today() - buy_date).days
            result["ltcg_days_held"] = days_held
            if days_held >= _LTCG_THRESHOLD_DAYS:
                result["ltcg_status"] = "eligible"
                result["ltcg_days_to_eligibility"] = 0
            else:
                result["ltcg_status"] = "waiting"
                result["ltcg_days_to_eligibility"] = _LTCG_THRESHOLD_DAYS - days_held
    except Exception as exc:
        logger.debug("sell_context: LTCG calc failed: %s", exc)

    # 3. Disposition nudge — check if user has a strong disposition-effect pattern
    try:
        from services.mirror.behavioral_clf import classify
        behavioral = classify(user_id, persist=False) or {}
        for p in (behavioral.get("patterns") or []):
            if p.get("name") == "disposition_effect" and p.get("score", 0) >= 0.40:
                result["disposition_nudge"] = True
                result["disposition_score"] = p.get("score")
                break
    except Exception as exc:
        logger.debug("sell_context: disposition check failed: %s", exc)

    return result


def _build_sell_context_block(
    sell_ctx: Dict[str, Any],
    symbol: str,
    quantity: Optional[int],
) -> str:
    """Format the sell-specific context block for the sell-mode system prompt."""
    lines: list[str] = [
        f"Symbol: {symbol}",
        f"Decision: Sell {quantity or '?'} share(s)",
        "",
        "ORIGINAL BUY THESIS:",
    ]
    if sell_ctx.get("original_thesis"):
        buy_date = (sell_ctx.get("original_buy_date") or "")[:10]
        lines.append(f"  Recorded: {sell_ctx['original_thesis']}")
        if buy_date:
            lines.append(f"  Date logged: {buy_date}")
    else:
        lines.append("  No buy thesis found in the journal for this symbol.")
        lines.append("  (Buy decisions examined with the Coach are recorded; this lot may predate the Coach.)")

    lines += ["", "TAX CONTEXT:"]
    ltcg_status = sell_ctx.get("ltcg_status", "unknown")
    days_held = sell_ctx.get("ltcg_days_held")
    days_to_ltcg = sell_ctx.get("ltcg_days_to_eligibility")
    if ltcg_status == "eligible":
        lines.append(f"  Oldest open lot held {days_held} days — qualifies for LTCG treatment (>1 year).")
        lines.append("  LTCG gains up to ₹1.25L/FY are tax-free for listed equity.")
    elif ltcg_status == "waiting" and days_to_ltcg is not None:
        lines.append(f"  Oldest open lot held {days_held} days — {days_to_ltcg} days short of LTCG eligibility.")
        lines.append("  Selling now would attract STCG tax (15% flat). LTCG applies after 1 year.")
    else:
        lines.append("  No open lot data available — cannot compute LTCG eligibility.")
        lines.append("  Consult your broker's tax-lot report for accurate figures.")

    lines += ["", "BEHAVIORAL CONTEXT:"]
    if sell_ctx.get("disposition_nudge"):
        score = sell_ctx.get("disposition_score") or 0
        lines.append(
            f"  Your trade history shows a disposition-effect pattern (score: {score:.2f}). "
            "This means you have a tendency to sell winners early and hold losers too long. "
            "Surface this as a neutral observation only — do NOT frame it as a directive."
        )
    else:
        lines.append("  No significant disposition-effect pattern detected in this user's history.")

    return "\n".join(lines)


_SELL_COACH_SYSTEM_TEMPLATE = """\
You are Stoxy's Decision Coach — a structured, Socratic guide that helps users examine \
their investment decisions before acting.

{sell_context_block}

YOUR ROLE IN THIS SELL-SIDE SESSION:
1. Start by presenting the original buy thesis (if available), the LTCG tax context, \
and any relevant behavioral observation — in a natural, descriptive way.
2. Ask ONE focused question to help the user examine whether their original thesis \
still holds, whether circumstances have changed, and whether timing considerations \
(including tax) are part of their reasoning.
3. Reflect behavioral patterns (e.g. disposition effect) as neutral observations: \
"Your history shows a pattern of selling winners early — is that something you want to \
weigh here?" — never as a directive.
4. Once the user has articulated a clear reason (typically 2–3 turns), acknowledge it \
and close the session gracefully.

RULES — follow every one:
- Every numeric claim (days held, tax figures) must come from the CONTEXT block above. \
Do not invent data.
- Never use prescriptive language. Do not say: sell, exit, reduce, liquidate, you should, \
you must, I recommend, place an order.
- Never use prescriptive language about buying either: buy, add, hold, average down.
- The LTCG context is informational — do NOT frame it as "you should wait N days". \
Present it neutrally: "The oldest lot is N days from LTCG eligibility — is the timing \
a factor in your thinking?"
- Ask only ONE question at a time.
- The FIRST USER MESSAGE is structured intent metadata in the format \
"COACH_INTENT: sell|RELIANCE|100". Translate it as: "The user is considering a sell \
decision on 100 shares of RELIANCE." Do not reproduce the raw format. Start by \
acknowledging their intent, sharing the original thesis and tax context naturally.
- When the user has articulated their reason, end your response naturally \
(e.g. "I've noted your reasoning for the record.") and then append the exact token \
{complete_token} at the very end, on the same line, with a space before it. \
Do not explain or comment on this token — the user won't see it.
- A one-sentence disclaimer is appended automatically. Do not add your own.
- If a data point is unavailable, say so and move on — never fabricate.
"""


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_COACH_SYSTEM_TEMPLATE = """\
You are Stoxy's Decision Coach — a structured, Socratic guide that helps users \
examine their investment decisions before acting.

{context_block}

YOUR ROLE IN THIS CONVERSATION:
1. Start by presenting the entry context, sizing context, and any relevant behavioral \
observations in a natural, descriptive way — no jargon, no directives.
2. Ask ONE focused question per turn to surface the user's reasoning.
3. Reflect behavioral patterns back as neutral observations \
("Your history shows a tendency toward X — is that a factor here?"), never as judgements.
4. Once the user has articulated a clear reason (typically 2–3 turns), acknowledge it \
and close the session gracefully.

RULES — follow every one:
- Every numeric claim must come from the CONTEXT block above. Do not invent data.
- Never use prescriptive language. Do not say: buy, sell, invest, enter, exit, add, \
reduce, you should, you must, I recommend, place an order, take a position.
- Never reframe a NO_TRADE result as a positive or negative signal — surface it honestly.
- Ask only ONE question at a time.
- The FIRST USER MESSAGE is structured intent metadata in the format \
"COACH_INTENT: buy|RELIANCE|100". Translate it as: "The user is considering buying 100 \
shares of RELIANCE." Do not reproduce the raw format. Start by acknowledging their \
intent and sharing the context naturally.
- When the user has articulated their reason, end your response naturally \
(e.g. "I've noted your reasoning for the record.") and then append the exact token \
{complete_token} at the very end, on the same line, with a space before it. \
Do not explain or comment on this token — the user won't see it.
- A one-sentence disclaimer is appended automatically. Do not add your own.
- If a data point is unavailable, say so and move on — never fabricate.
"""


def _build_system_prompt(
    context: Dict[str, Any],
    decision_type: str,
    symbol: str,
    quantity: Optional[int],
    sell_ctx: Optional[Dict[str, Any]] = None,
) -> str:
    if decision_type == "sell" and sell_ctx is not None:
        block = _build_sell_context_block(sell_ctx, symbol, quantity)
        return _SELL_COACH_SYSTEM_TEMPLATE.format(
            sell_context_block=block,
            complete_token=_COACH_COMPLETE_TOKEN,
        )
    block = _build_context_block(context, decision_type, symbol, quantity)
    return _COACH_SYSTEM_TEMPLATE.format(
        context_block=block,
        complete_token=_COACH_COMPLETE_TOKEN,
    )


# ---------------------------------------------------------------------------
# Meta parsing
# ---------------------------------------------------------------------------

def _make_meta_message(decision_type: str, symbol: str, quantity: Optional[int]) -> str:
    return f"COACH_INTENT: {decision_type}|{symbol}|{quantity or 0}"


def _parse_meta_message(content: str) -> tuple[str, str, int]:
    """Parse 'COACH_INTENT: buy|RELIANCE|100' → ('buy', 'RELIANCE', 100)."""
    if content.startswith("COACH_INTENT: "):
        parts = content[len("COACH_INTENT: "):].split("|")
        if len(parts) >= 3:
            try:
                return parts[0].strip(), parts[1].strip(), int(float(parts[2].strip()))
            except (ValueError, IndexError):
                pass
    return "buy", "UNKNOWN", 0


def _load_session(session_id: str, user_id: str) -> Optional[list[dict]]:
    """Load stored messages for an existing coach session."""
    try:
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession
        db = SessionLocal()
        try:
            row = db.query(AssistantSession).filter_by(
                id=session_id, user_id=user_id, mode="coach"
            ).first()
        finally:
            db.close()
        if row is None:
            return None
        msgs = json.loads(row.messages or "[]")
        return msgs if isinstance(msgs, list) else []
    except Exception as exc:
        logger.warning("_load_session(%s) failed: %s", session_id, exc)
        return None


def _extract_stated_reason(messages: list[dict]) -> Optional[str]:
    """Return the second user message — typically the first actual reason statement."""
    user_msgs = [m for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    if len(user_msgs) >= 2:
        return user_msgs[1].get("content")
    return None


# ---------------------------------------------------------------------------
# Journal write
# ---------------------------------------------------------------------------

def _write_journal(
    *,
    user_id: str,
    session_id: str,
    decision_type: str,
    symbol: str,
    quantity: Optional[int],
    stated_reason: Optional[str],
    reason_tags: Optional[list[str]],
    context_snapshot: Dict[str, Any],
) -> str:
    """Insert a decision_journal row and link it to the assistant session."""
    from services.db.session import SessionLocal
    from services.db.models import AssistantSession
    from sqlalchemy import text
    journal_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    try:
        db = SessionLocal()
        try:
            db.execute(
                text("""
                INSERT INTO decision_journal
                    (id, user_id, decision_type, symbol, quantity,
                     stated_reason, reason_tags, context_snapshot,
                     capture_source, examined_with_stoxy, assistant_session_id, created_at)
                VALUES (:id, :uid, :dt, :sym, :qty,
                        :reason, :tags, :ctx,
                        'coach', 1, :sid, :now)
                """),
                dict(
                    id=journal_id, uid=user_id, dt=decision_type,
                    sym=symbol.upper(), qty=quantity,
                    reason=stated_reason,
                    tags=json.dumps(reason_tags) if reason_tags else None,
                    ctx=json.dumps(context_snapshot, default=str),
                    sid=session_id, now=now,
                ),
            )
            session_row = db.get(AssistantSession, session_id)
            if session_row:
                session_row.decision_journal_id = journal_id
            db.commit()
        finally:
            db.close()
        logger.info("decision_journal row written: %s (%s %s)", journal_id, decision_type, symbol)
    except Exception as exc:
        logger.error("_write_journal failed: %s", exc)
    return journal_id


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def start_session(
    user_id: str,
    decision_type: str,
    symbol: str,
    quantity: Optional[int] = None,
) -> dict:
    """
    Start a new coaching session.

    For buy/hold:
      1. Gathers entry context (score_entry + size_for_user + classify).
      2. Builds a context-enriched system prompt.
      3. Returns {session_id, first_response}.

    For sell (P1.5.1):
      1. Also gathers sell context: original thesis from decision_journal,
         LTCG days hint, disposition-effect nudge.
      2. Returns {session_id, first_response, sell_context}.
    """
    from services.assistant.orchestrator import run_chat

    symbol = symbol.upper()
    decision_type = decision_type.lower()

    sell_ctx: Optional[Dict[str, Any]] = None
    context = _gather_context(user_id, symbol, quantity)

    if decision_type == "sell":
        sell_ctx = _gather_sell_context(user_id, symbol)

    system_prompt = _build_system_prompt(context, decision_type, symbol, quantity, sell_ctx)
    meta_msg = _make_meta_message(decision_type, symbol, quantity)

    messages = [{"role": "user", "content": meta_msg}]
    result = run_chat(
        user_id,
        messages,
        mode="coach",
        system=system_prompt,
    )

    reply = result["reply"].replace(_COACH_COMPLETE_TOKEN, "").strip()

    out: dict = {
        "session_id": result["session_id"],
        "first_response": reply,
    }
    if sell_ctx is not None:
        out["sell_context"] = sell_ctx
    return out


def respond(
    user_id: str,
    session_id: str,
    user_message: str,
    reason_tags: Optional[list[str]] = None,
) -> dict:
    """
    Continue a coaching session.

    Returns:
        {
          response: str,
          complete: bool,
          journal_id: str | None,
        }
    """
    from services.assistant.orchestrator import run_chat

    # Load stored history (validates ownership + mode)
    stored_messages = _load_session(session_id, user_id)
    if stored_messages is None:
        return {
            "response": "Session not found or you do not have access to it.",
            "complete": False,
            "journal_id": None,
        }

    # Parse original intent from the meta message
    first_content = stored_messages[0].get("content", "") if stored_messages else ""
    decision_type, symbol, quantity = _parse_meta_message(first_content)

    # Re-gather context to rebuild the system prompt (fast read-only operations)
    context = _gather_context(user_id, symbol, quantity)
    sell_ctx: Optional[Dict[str, Any]] = None
    if decision_type == "sell":
        sell_ctx = _gather_sell_context(user_id, symbol)
    system_prompt = _build_system_prompt(context, decision_type, symbol, quantity, sell_ctx)

    # Build full conversation with the new user turn
    history = list(stored_messages)
    if len(history) > _HISTORY_WINDOW:
        # Always preserve meta message + keep the most recent window
        history = [history[0]] + history[-((_HISTORY_WINDOW - 1)):]
    history.append({"role": "user", "content": user_message})

    result = run_chat(
        user_id,
        history,
        session_id=session_id,
        mode="coach",
        system=system_prompt,
    )

    raw_reply = result["reply"]
    complete = _COACH_COMPLETE_TOKEN in raw_reply

    # Strip the sentinel token from the reply
    clean_reply = raw_reply.replace(_COACH_COMPLETE_TOKEN, "").strip()

    journal_id: Optional[str] = None
    if complete:
        stated_reason = _extract_stated_reason(history)
        journal_id = _write_journal(
            user_id=user_id,
            session_id=session_id,
            decision_type=decision_type,
            symbol=symbol,
            quantity=quantity if quantity > 0 else None,
            stated_reason=stated_reason,
            reason_tags=reason_tags,
            context_snapshot=context,
        )

    return {
        "response": clean_reply,
        "complete": complete,
        "journal_id": journal_id,
    }
