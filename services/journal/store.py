"""
Decision Journal — store layer (P1.11)

Provides:
  write_postback_row(user_id, symbol, side, quantity, price, trade_ts)
      → journal_id  (capture_source='postback', examined_with_stoxy=0)

  get_entries(user_id, *, limit, offset, symbol, decision_type)
      → list[dict]

  get_entry(user_id, journal_id)
      → dict | None

Coach-written rows (capture_source='coach', examined_with_stoxy=1) are
written by services.assistant.coach._write_journal — not by this module.
This module only handles postback capture (the impulse/control-group path).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("stoxy.journal.store")

_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key in ("reason_tags", "context_snapshot"):
        if d.get(key) and isinstance(d[key], str):
            try:
                d[key] = json.loads(d[key])
            except (json.JSONDecodeError, ValueError):
                pass
    return d


def write_postback_row(
    *,
    user_id: str,
    symbol: str,
    side: str,
    quantity: float,
    price: float,
    trade_ts: str,
) -> str:
    """
    Write a decision_journal row for a postback-captured trade.

    These rows represent impulse trades — executed without coaching.
    They form the control group in the examined-vs-impulse scorecard.

    Args:
        side: 'buy' or 'sell' (maps to decision_type)

    Returns:
        journal_id (UUID string)
    """
    journal_id = str(uuid.uuid4())
    decision_type = "buy" if side.lower() == "buy" else "sell"
    now = datetime.now(timezone.utc).isoformat()

    try:
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO decision_journal
                    (id, user_id, decision_type, symbol, quantity, intended_price,
                     capture_source, examined_with_stoxy, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'postback', 0, ?)
                """,
                (journal_id, user_id, decision_type, symbol.upper(), quantity, price, now),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info(
            "Postback journal row: %s  user=%s %s %s qty=%s",
            journal_id, user_id, decision_type, symbol, quantity,
        )
    except Exception as exc:
        logger.error("write_postback_row failed: %s", exc)

    return journal_id


def get_entries(
    user_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
    symbol: Optional[str] = None,
    decision_type: Optional[str] = None,
) -> list[dict]:
    """Return journal entries for a user, newest first."""
    try:
        conn = _get_conn()
        try:
            where = "WHERE user_id = ?"
            params: list[Any] = [user_id]
            if symbol:
                where += " AND symbol = ?"
                params.append(symbol.upper())
            if decision_type:
                where += " AND decision_type = ?"
                params.append(decision_type.lower())
            params += [limit, offset]
            rows = conn.execute(
                f"""
                SELECT id, user_id, decision_type, symbol, quantity, intended_price,
                       stated_reason, reason_tags, context_snapshot,
                       capture_source, examined_with_stoxy, assistant_session_id,
                       created_at, realized_pnl, outcome_pct, outcome_evaluated_at
                FROM decision_journal
                {where}
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
            total_row = conn.execute(
                f"SELECT COUNT(*) AS n FROM decision_journal {where.replace(' LIMIT ? OFFSET ?', '')}",
                params[:-2],
            ).fetchone()
        finally:
            conn.close()
        return [_row_to_dict(r) for r in rows], (total_row["n"] if total_row else 0)
    except Exception as exc:
        logger.error("get_entries(%s) failed: %s", user_id, exc)
        return [], 0


def get_entry(user_id: str, journal_id: str) -> Optional[dict]:
    """Return a single journal entry, or None if not found / not owned."""
    try:
        conn = _get_conn()
        try:
            row = conn.execute(
                """
                SELECT id, user_id, decision_type, symbol, quantity, intended_price,
                       stated_reason, reason_tags, context_snapshot,
                       capture_source, examined_with_stoxy, assistant_session_id,
                       created_at, realized_pnl, outcome_pct, outcome_evaluated_at
                FROM decision_journal
                WHERE id = ? AND user_id = ?
                """,
                (journal_id, user_id),
            ).fetchone()
        finally:
            conn.close()
        return _row_to_dict(row) if row else None
    except Exception as exc:
        logger.error("get_entry(%s, %s) failed: %s", user_id, journal_id, exc)
        return None
