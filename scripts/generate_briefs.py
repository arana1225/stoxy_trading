"""
generate_briefs.py — P2.4

Batch-generate Holdings-Aware Daily Briefs for all users with connected broker accounts.
Designed to run at 08:30 IST daily via cron or task scheduler.

Usage:
    python -m scripts.generate_briefs
    python -m scripts.generate_briefs --dry-run
    python -m scripts.generate_briefs --user-id <uuid>
"""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("stoxy.scripts.generate_briefs")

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
    conn.row_factory = sqlite3.Row
    return conn


def _get_active_user_ids() -> list[str]:
    """Return user IDs that have at least one active broker account."""
    conn = _db_conn()
    try:
        rows = conn.execute(
            "SELECT DISTINCT user_id FROM user_broker_accounts WHERE status='active'"
        ).fetchall()
        return [r["user_id"] for r in rows]
    except Exception as exc:
        logger.warning("Could not query active user IDs: %s", exc)
        return []
    finally:
        conn.close()


def generate_for_user(user_id: str, dry_run: bool = False) -> bool:
    try:
        if dry_run:
            logger.info("[dry-run] Would generate brief for user_id=%s", user_id)
            return True
        from services.brief.builder import build_daily_brief
        result = build_daily_brief(user_id)
        teaser = result.get("teaser", "")[:80]
        logger.info("Brief generated user_id=%s brief_date=%s teaser='%s…'",
                    user_id, result.get("brief_date"), teaser)
        return True
    except Exception as exc:
        logger.error("Brief generation failed user_id=%s: %s", user_id, exc)
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Holdings-Aware Daily Briefs")
    parser.add_argument("--dry-run", action="store_true", help="Log what would happen without generating")
    parser.add_argument("--user-id", help="Generate for a single user only")
    args = parser.parse_args()

    if args.user_id:
        user_ids = [args.user_id]
    else:
        user_ids = _get_active_user_ids()
        logger.info("Found %d active user(s)", len(user_ids))

    if not user_ids:
        logger.info("No active users found — nothing to do")
        return

    ok = 0
    fail = 0
    for uid in user_ids:
        success = generate_for_user(uid, dry_run=args.dry_run)
        if success:
            ok += 1
        else:
            fail += 1

    logger.info("Done: %d ok, %d failed", ok, fail)
    if fail > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
