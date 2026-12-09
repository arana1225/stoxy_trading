"""
Decision Journal — Impact Scorecard (P1.11)

compute_scorecard(user_id) → {
    examined: {count, avg_pct, total_pnl},
    impulse:  {count, avg_pct, total_pnl},
    delta:    {avg_pct, total_pnl},
    evaluated_count: int,   # total rows with outcomes filled
    note: str,
}

SEBI framing:
  The comparison is "examined vs. impulse" — decisions where the user walked
  through the coach flow vs. decisions made without it.
  NEVER frame this as "obeyed Stoxy vs. didn't".
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Optional

logger = logging.getLogger("stoxy.journal.scorecard")

_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _group_stats(conn: sqlite3.Connection, user_id: str, examined: int) -> dict:
    """Compute aggregate stats for one group (examined=1 or examined=0)."""
    row = conn.execute(
        """
        SELECT
            COUNT(*)                          AS count,
            AVG(outcome_pct)                  AS avg_pct,
            SUM(realized_pnl)                 AS total_pnl,
            COUNT(outcome_pct)                AS evaluated_count
        FROM decision_journal
        WHERE user_id = ?
          AND examined_with_stoxy = ?
        """,
        (user_id, examined),
    ).fetchone()

    if not row or row["count"] == 0:
        return {"count": 0, "avg_pct": None, "total_pnl": None, "evaluated_count": 0}

    return {
        "count": row["count"],
        "avg_pct": round(row["avg_pct"], 2) if row["avg_pct"] is not None else None,
        "total_pnl": round(row["total_pnl"], 2) if row["total_pnl"] is not None else None,
        "evaluated_count": row["evaluated_count"],
    }


def compute_scorecard(user_id: str) -> dict:
    """
    Compute the examined-vs-impulse scorecard for a user.

    Only rows with outcome_pct filled (by the evaluator job) contribute
    to avg_pct and total_pnl.  count always reflects total journal entries.
    """
    try:
        conn = _get_conn()
        try:
            examined = _group_stats(conn, user_id, examined=1)
            impulse  = _group_stats(conn, user_id, examined=0)
        finally:
            conn.close()

        # Delta: only meaningful when both groups have evaluated outcomes
        delta_avg_pct: Optional[float] = None
        delta_total_pnl: Optional[float] = None

        if examined["avg_pct"] is not None and impulse["avg_pct"] is not None:
            delta_avg_pct = round(examined["avg_pct"] - impulse["avg_pct"], 2)
        if examined["total_pnl"] is not None and impulse["total_pnl"] is not None:
            delta_total_pnl = round(examined["total_pnl"] - impulse["total_pnl"], 2)

        # Human-readable note
        total_entries = examined["count"] + impulse["count"]
        evaluated = examined["evaluated_count"] + impulse["evaluated_count"]
        if total_entries == 0:
            note = "No journal entries yet. Use the Decision Coach before your next trade to start building your record."
        elif evaluated == 0:
            note = (
                f"{total_entries} decision(s) recorded. "
                "Outcomes will appear once trades mature (≥21 trading days)."
            )
        else:
            note = (
                f"{total_entries} decision(s) recorded, {evaluated} with outcomes. "
                "The delta shows how examined decisions compare to impulse trades so far."
            )

        return {
            "examined": examined,
            "impulse": impulse,
            "delta": {"avg_pct": delta_avg_pct, "total_pnl": delta_total_pnl},
            "evaluated_count": evaluated,
            "note": note,
        }

    except Exception as exc:
        logger.error("compute_scorecard(%s) failed: %s", user_id, exc)
        return {
            "examined": {"count": 0, "avg_pct": None, "total_pnl": None, "evaluated_count": 0},
            "impulse":  {"count": 0, "avg_pct": None, "total_pnl": None, "evaluated_count": 0},
            "delta": {"avg_pct": None, "total_pnl": None},
            "evaluated_count": 0,
            "note": "Scorecard unavailable.",
        }
