"""
sync_holdings.py — P1.1 scheduled sync script.

Runs every 30 min during market hours (09:00–15:45 IST) and once post-close
(~16:15 IST) to keep user_holdings_snapshot current.

Cron examples (IST = UTC+5:30):
  # Every 30 min, Mon–Fri, 09:00–15:45 IST (03:30–10:15 UTC)
  */30 3-9 * * 1-5 /app/venv311/bin/python -m scripts.sync_holdings

  # Post-close IST 16:15 = UTC 10:45
  45 10 * * 1-5 /app/venv311/bin/python -m scripts.sync_holdings

Usage:
  python -m scripts.sync_holdings [--user <user_id>]
"""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("stoxy.sync_holdings")

_REPO_ROOT = Path(__file__).parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"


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


def _get_active_users() -> list[str]:
    """Return user_ids with an active Zerodha account."""
    conn = _db_conn()
    try:
        rows = conn.execute(
            "SELECT DISTINCT user_id FROM user_broker_accounts "
            "WHERE broker='zerodha' AND status='active'"
        ).fetchall()
    finally:
        conn.close()
    return [r["user_id"] for r in rows]


def sync_one(user_id: str) -> None:
    from services.portfolio.sync import sync_holdings
    try:
        rows = sync_holdings(user_id)
        logger.info("user_id=%s synced %d holdings", user_id, len(rows))
    except Exception as exc:
        logger.error("Holdings sync failed for user_id=%s: %s", user_id, exc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync Zerodha holdings for all active users.")
    parser.add_argument("--user", help="Sync a single user_id (default: all active users).")
    args = parser.parse_args()

    if args.user:
        users = [args.user]
    else:
        users = _get_active_users()
        logger.info("Found %d active user(s) to sync.", len(users))

    ok = failed = 0
    for uid in users:
        try:
            sync_one(uid)
            ok += 1
        except Exception:
            failed += 1

    logger.info("Holdings sync complete. ok=%d failed=%d", ok, failed)
    sys.exit(1 if failed and not ok else 0)


if __name__ == "__main__":
    main()
