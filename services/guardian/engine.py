"""
Guardian engine — P2.1

evaluate_trade(user_id, order_id, trade_payload)
  → evaluates all rules, persists guardian_events, fires intervention message,
    sends OneSignal push.

Intervention messages use claude-haiku-4-5-20251001 (fast, cheap) + output_guard.
Never prescriptive — purely Socratic / observational.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("stoxy.guardian.engine")

_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"
_HAIKU_MODEL = "claude-haiku-4-5-20251001"

_RULE_PROMPT_TEMPLATES: Dict[str, str] = {
    "revenge_trade": (
        "A user just bought {symbol} {minutes_since_loss} minutes after realizing a "
        "₹{loss_inr:,.0f} loss on the same stock. Your role is Stoxy's Guardian — "
        "a calm, non-prescriptive observer. Write ONE short paragraph (2-3 sentences, max 60 words) "
        "that: (1) surfaces the pattern neutrally ('I noticed you bought {symbol} again...'), "
        "(2) names the pattern without labelling the user negatively, "
        "(3) ends with ONE Socratic question that invites reflection. "
        "Do NOT say sell, buy, hold, exit, add, reduce, invest. "
        "Do NOT use the word 'revenge'. SEBI disclaimer will be appended automatically."
    ),
    "oversizing": (
        "A user's position in {symbol} has grown to {symbol_pct:.1f}% of their portfolio "
        "(your threshold is {threshold_pct:.0f}%). Write ONE short paragraph (2-3 sentences, max 60 words) "
        "that: (1) observes the concentration neutrally, "
        "(2) references their portfolio context, "
        "(3) ends with ONE Socratic question about their intended sizing approach. "
        "Do NOT say sell, buy, hold, exit, add, reduce, invest, you should, you must. "
        "SEBI disclaimer will be appended automatically."
    ),
    "concentration_spike": (
        "A user's {sector} sector exposure has reached {sector_pct:.1f}% of their portfolio "
        "(your threshold is {threshold_pct:.0f}%). This was triggered by their latest trade in {symbol}. "
        "Write ONE short paragraph (2-3 sentences, max 60 words) that: "
        "(1) observes the sector concentration neutrally, "
        "(2) does not judge the decision, "
        "(3) ends with ONE Socratic question about diversification intent. "
        "Do NOT say sell, buy, hold, exit, add, reduce, invest, you should, you must. "
        "SEBI disclaimer will be appended automatically."
    ),
}


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _build_intervention_message(rule_name: str, context: Dict[str, Any]) -> Optional[str]:
    """Generate a Socratic intervention using Haiku + output_guard."""
    template = _RULE_PROMPT_TEMPLATES.get(rule_name)
    if not template:
        return None

    try:
        prompt = template.format(**context)
    except KeyError as exc:
        logger.warning("prompt template key missing for %s: %s", rule_name, exc)
        return None

    try:
        from services.llm.claude_provider import complete, _get_client
        if _get_client() is None:
            return None
        reply = complete(
            messages=[{"role": "user", "content": prompt}],
            model=_HAIKU_MODEL,
            max_tokens=120,
            temperature=0.4,
        )
        if not reply:
            return None
        from services.llm.output_guard import guard
        return guard(reply, tool_data={})
    except Exception as exc:
        logger.warning("intervention message generation failed: %s", exc)
        return None


def _send_onesignal_push(user_id: str, message: str, event_id: str) -> bool:
    """Send a OneSignal push notification. Returns True on success."""
    api_key = os.getenv("ONESIGNAL_API_KEY", "")
    app_id = os.getenv("ONESIGNAL_APP_ID", "")
    if not api_key or not app_id:
        logger.debug("OneSignal not configured — skipping push for event %s", event_id)
        return False

    try:
        import urllib.request
        payload = json.dumps({
            "app_id": app_id,
            "filters": [{"field": "tag", "key": "user_id", "relation": "=", "value": user_id}],
            "headings": {"en": "Stoxy Guardian"},
            "contents": {"en": message[:150]},
            "data": {"guardian_event_id": event_id},
        }).encode()
        req = urllib.request.Request(
            "https://onesignal.com/api/v1/notifications",
            data=payload,
            headers={
                "Authorization": f"Basic {api_key}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status == 200
    except Exception as exc:
        logger.warning("OneSignal push failed: %s", exc)
        return False


def _persist_event(
    user_id: str,
    order_id: str,
    rule_name: str,
    severity: str,
    message: Optional[str],
    trade_payload: Dict[str, Any],
    push_sent: bool,
) -> str:
    event_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    try:
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO guardian_events
                    (id, user_id, trigger_order_id, rule_name, severity,
                     intervention_message, trade_payload, push_sent, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id, user_id, order_id, rule_name, severity,
                    message, json.dumps(trade_payload, default=str),
                    1 if push_sent else 0, now,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        logger.error("persist_event failed: %s", exc)
    return event_id


def evaluate_trade(
    user_id: str,
    order_id: str,
    trade_payload: Dict[str, Any],
) -> List[str]:
    """
    Evaluate all Guardian rules against the completed trade.
    Returns a list of guardian_event IDs that were created.
    Called from postback_handler after a COMPLETE trade is persisted.
    """
    from services.guardian.rules import (
        _load_settings,
        check_revenge_trade,
        check_oversizing,
        check_concentration_spike,
    )

    symbol = (trade_payload.get("tradingsymbol") or trade_payload.get("symbol") or "").upper()
    side = (trade_payload.get("transaction_type") or trade_payload.get("side") or "").upper()
    qty = int(trade_payload.get("quantity") or trade_payload.get("qty") or 0)
    price = float(trade_payload.get("average_price") or trade_payload.get("price") or 0.0)

    if not symbol or not side:
        return []

    settings = _load_settings(user_id)
    if not settings.get("enabled", 1):
        return []

    triggered_events: List[str] = []

    rule_checks = [
        check_revenge_trade(user_id, symbol, side, settings),
        check_oversizing(user_id, symbol, qty, price, settings),
        check_concentration_spike(user_id, symbol, qty, price, settings),
    ]

    for result in rule_checks:
        if result is None:
            continue

        rule_name = result["rule_name"]
        severity = result["severity"]
        context = result["context"]

        message = _build_intervention_message(rule_name, context)
        push_sent = False
        if message:
            push_sent = _send_onesignal_push(user_id, message, "pending")

        event_id = _persist_event(
            user_id=user_id,
            order_id=order_id,
            rule_name=rule_name,
            severity=severity,
            message=message,
            trade_payload=trade_payload,
            push_sent=push_sent,
        )
        triggered_events.append(event_id)
        logger.info("Guardian: %s rule triggered for user %s — event %s", rule_name, user_id, event_id)

    return triggered_events
