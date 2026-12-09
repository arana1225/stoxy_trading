"""
P1.3 — Kite Postback v2 handler.

Verifies the HMAC checksum, maps the Kite broker_user_id to our Supabase
user_id, enforces replay protection, then inserts a postback-sourced trade
row into user_trade_history.

HMAC contract (Kite Postback v2):
  checksum = sha256(order_id + order_timestamp + ZERODHA_API_SECRET)

Replay protection:
  Checks (user_id, broker_order_id, source='postback') before inserting.
  Postback rows carry no broker_trade_id; the EOD accumulation job inserts
  the authoritative row (with broker_trade_id) and removes the postback row.

Guardian hook:
  _guardian_trigger_hook() is a Wave-2 placeholder called after every
  successful insert. Wire services.guardian.evaluate_trade() there in P2.1.

SECURITY:
  - Raw tokens and PII-heavy payloads are never logged.
  - ZERODHA_API_SECRET read from env; function fails closed if absent.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"

# Kite fires postbacks for many order states; we only persist filled orders.
_TERMINAL_STATUSES = {"COMPLETE"}


# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------

def _db_conn() -> sqlite3.Connection:
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3  # type: ignore[import]
            conn = sqlcipher3.connect(str(_DB_PATH))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(_DB_PATH))
    except ImportError:
        conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# HMAC verification
# ---------------------------------------------------------------------------

def verify_hmac(order_id: str, timestamp: str, checksum: str) -> bool:
    """
    Verify Kite Postback v2 HMAC.
    Returns False (fail closed) when ZERODHA_API_SECRET is not configured.
    """
    api_secret = os.getenv("ZERODHA_API_SECRET", "")
    if not api_secret:
        logger.error("ZERODHA_API_SECRET not set — rejecting postback (fail closed).")
        return False
    expected = hashlib.sha256((order_id + timestamp + api_secret).encode()).hexdigest()
    return expected == checksum


# ---------------------------------------------------------------------------
# DB look-ups
# ---------------------------------------------------------------------------

def _lookup_account(conn: sqlite3.Connection, kite_user_id: str) -> dict | None:
    """Return {user_id, id} for the active Zerodha account matching kite_user_id."""
    row = conn.execute(
        "SELECT id, user_id FROM user_broker_accounts "
        "WHERE broker='zerodha' AND broker_user_id=? AND status='active' LIMIT 1",
        (kite_user_id,),
    ).fetchone()
    return dict(row) if row else None


def _is_replay(conn: sqlite3.Connection, user_id: str, order_id: str) -> bool:
    """Return True if we have already persisted a postback row for this order."""
    row = conn.execute(
        "SELECT id FROM user_trade_history "
        "WHERE user_id=? AND broker_order_id=? AND source='postback' LIMIT 1",
        (user_id, order_id),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# Timestamp parsing
# ---------------------------------------------------------------------------

def _parse_ts(raw: Any) -> str:
    """Convert Kite timestamp strings to ISO-8601; falls back to utcnow."""
    if not raw or str(raw).lower() in ("none", "nat", "null", ""):
        return datetime.utcnow().isoformat()
    if isinstance(raw, datetime):
        return raw.isoformat()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(str(raw).strip(), fmt).isoformat()
        except ValueError:
            continue
    return datetime.utcnow().isoformat()


# ---------------------------------------------------------------------------
# Main handler
# ---------------------------------------------------------------------------

def handle_postback(payload: dict[str, Any]) -> dict[str, str]:
    """
    Process one Kite Postback v2 payload.

    Returns:
      {"status": "ok"}                              — trade persisted
      {"status": "skipped", "reason": "<reason>"}   — legitimate skip
      {"status": "rejected", "reason": "hmac_failed"} — HMAC mismatch
    Raises on unexpected internal errors (caller returns 200 anyway).
    SECURITY: never log the full payload (contains user PII).
    """
    order_id  = str(payload.get("order_id", ""))
    status    = str(payload.get("status", ""))
    timestamp = str(payload.get("order_timestamp", ""))
    checksum  = str(payload.get("checksum", ""))
    kite_uid  = str(payload.get("user_id", ""))

    # --- HMAC (fail closed) ---
    if not verify_hmac(order_id, timestamp, checksum):
        logger.warning("Postback HMAC failed for order_id=%s", order_id)
        return {"status": "rejected", "reason": "hmac_failed"}

    # --- Only persist fully-filled orders ---
    if status not in _TERMINAL_STATUSES:
        return {"status": "skipped", "reason": f"non_terminal:{status}"}

    conn = _db_conn()
    try:
        # --- Map Kite user → our account ---
        account = _lookup_account(conn, kite_uid)
        if not account:
            logger.warning("Postback: no active account for kite_user_id=%s", kite_uid)
            return {"status": "skipped", "reason": "unknown_kite_user"}

        user_id    = account["user_id"]
        account_id = account["id"]

        # --- Replay protection ---
        if _is_replay(conn, user_id, order_id):
            return {"status": "skipped", "reason": "replay"}

        # --- Extract fields ---
        tx_type  = str(payload.get("transaction_type", "")).upper()
        side     = "buy" if tx_type == "BUY" else "sell"
        symbol   = str(payload.get("tradingsymbol", ""))
        exchange = str(payload.get("exchange", "NSE"))
        # filled_quantity is authoritative for a COMPLETE order
        qty   = float(payload.get("filled_quantity") or payload.get("quantity") or 0)
        price = float(payload.get("average_price") or payload.get("price") or 0)
        trade_ts = _parse_ts(
            payload.get("exchange_timestamp") or payload.get("order_timestamp")
        )

        conn.execute(
            """
            INSERT INTO user_trade_history
              (user_id, broker_account_id, broker_trade_id, broker_order_id,
               symbol, exchange, side, quantity, price, trade_ts,
               brokerage, stt, stamp_duty, gst, other_charges, source)
            VALUES (?,?,NULL,?,?,?,?,?,?,?,0,0,0,0,0,'postback')
            """,
            (user_id, account_id, order_id, symbol, exchange, side, qty, price, trade_ts),
        )
        conn.commit()

        logger.info(
            "Postback persisted: user=%s order=%s symbol=%s side=%s qty=%s",
            user_id, order_id, symbol, side, qty,
        )

        # --- P1.11: Write impulse-capture journal row (examined_with_stoxy=0) ---
        _write_journal_row(user_id=user_id, symbol=symbol, side=side, qty=qty, price=price, trade_ts=trade_ts)

        # --- Wave-2 Guardian hook ---
        _guardian_trigger_hook(user_id=user_id, order_id=order_id, payload=payload)

        return {"status": "ok"}

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P1.11 — Journal impulse capture
# ---------------------------------------------------------------------------

def _write_journal_row(
    *, user_id: str, symbol: str, side: str, qty: float, price: float, trade_ts: str
) -> None:
    """
    Write a decision_journal row for a postback-captured trade.
    capture_source='postback', examined_with_stoxy=0 (the control group).
    Errors are swallowed so the postback response is never blocked.
    """
    try:
        from services.journal.store import write_postback_row
        write_postback_row(
            user_id=user_id,
            symbol=symbol,
            side=side,
            quantity=qty,
            price=price,
            trade_ts=trade_ts,
        )
    except Exception as exc:
        logger.warning("_write_journal_row skipped: %s", exc)


# ---------------------------------------------------------------------------
# Wave-2 placeholder
# ---------------------------------------------------------------------------

def _guardian_trigger_hook(
    *, user_id: str, order_id: str, payload: dict[str, Any]
) -> None:
    """Called after every successfully persisted postback trade. P2.1 wired."""
    try:
        from services.guardian import evaluate_trade
        evaluate_trade(user_id, order_id, payload)
    except Exception as exc:
        logger.warning("guardian hook failed (non-blocking): %s", exc)
