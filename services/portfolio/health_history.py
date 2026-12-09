"""V5 — daily portfolio-health-score snapshots + trend.

Captured opportunistically once per user per day when the overview loads (no cron):
`record_health_snapshot` is idempotent per day and failure-safe (a snapshot write must
never break the overview). `get_health_trend` returns the sparkline + a "since last week"
delta once at least two days exist.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import date as _date
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("stoxy.portfolio.health_history")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"

_SPARK_MAX = 30   # cap the sparkline at the last 30 days
_DELTA_DAYS = 7   # "since last week" comparison window


def record_health_snapshot(user_id: str, score: int, *, day: Optional[str] = None) -> None:
    """Upsert today's (or `day`'s) health score for the user. Idempotent per day;
    never raises — a snapshot failure must not break the caller (the overview)."""
    d = day or _date.today().isoformat()
    try:
        conn = sqlite3.connect(str(_DB_PATH))
        try:
            conn.execute(
                "INSERT INTO portfolio_health_snapshots (user_id, day, score, computed_at) "
                "VALUES (?, ?, ?, datetime('now')) "
                "ON CONFLICT(user_id, day) DO UPDATE SET score=excluded.score, computed_at=excluded.computed_at",
                (user_id, d, int(score)),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        logger.debug("record_health_snapshot failed for %s: %s", user_id, exc)


def get_health_trend(user_id: str, *, days: int = _SPARK_MAX) -> Optional[dict[str, Any]]:
    """Return {spark, delta_7d, as_of} or None when there aren't ≥2 days to trend.

    spark    : scores oldest→newest (last `days`)
    delta_7d : latest score minus the score from ~`_DELTA_DAYS` days earlier (None if absent)
    as_of    : the latest snapshot day
    """
    try:
        conn = sqlite3.connect(str(_DB_PATH))
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT day, score FROM portfolio_health_snapshots "
                "WHERE user_id=? ORDER BY day DESC LIMIT ?",
                (user_id, max(days, _DELTA_DAYS + 1)),
            ).fetchall()
        finally:
            conn.close()
    except Exception as exc:
        logger.debug("get_health_trend failed for %s: %s", user_id, exc)
        return None

    if len(rows) < 2:
        return None

    rows = list(reversed(rows))  # oldest → newest
    spark = [int(r["score"]) for r in rows][-days:]
    latest = rows[-1]
    as_of = str(latest["day"])

    # Nearest snapshot on/before (latest_day − _DELTA_DAYS); fall back to the oldest.
    from datetime import date, timedelta
    try:
        cutoff = date.fromisoformat(as_of) - timedelta(days=_DELTA_DAYS)
        prior = [r for r in rows[:-1] if date.fromisoformat(str(r["day"])) <= cutoff]
        ref = prior[-1] if prior else rows[0]
        delta_7d: Optional[int] = int(latest["score"]) - int(ref["score"])
    except Exception:
        delta_7d = None

    return {"spark": spark, "delta_7d": delta_7d, "as_of": as_of}
