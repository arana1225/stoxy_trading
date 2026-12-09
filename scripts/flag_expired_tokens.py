"""
flag_expired_tokens.py — P1.1 daily token-expiry script.

Kite tokens expire at ~06:00 IST each day. This script:
  1. Marks all Zerodha tokens past their expiry as 'expired' in the DB.
  2. Sends a OneSignal push ("Reconnect your Stoxy session") to affected users.
  3. Invalidates Redis holdings/positions cache for each expired user.

Cron (IST 06:05 = UTC 00:35):
  35 0 * * 1-5 /app/venv311/bin/python -m scripts.flag_expired_tokens

OneSignal push fires at 06:15 IST (UTC 00:45) — scheduled separately or
via the `--push` flag with a 10-min delay. For simplicity this script fires
the push immediately after flagging — schedule it at 06:05 and the push
arrives ~06:05–06:15 depending on OneSignal delivery latency.

Env vars:
  ONESIGNAL_APP_ID    — OneSignal application ID
  ONESIGNAL_API_KEY   — OneSignal REST API key
"""

from __future__ import annotations

import datetime
import logging
import os
import sqlite3
import sys
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("stoxy.flag_expired_tokens")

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


def flag_expired() -> list[str]:
    """
    Mark tokens past token_expires_at as 'expired'.
    Returns list of affected user_ids.
    """
    now_iso = datetime.datetime.utcnow().isoformat()
    conn = _db_conn()
    try:
        rows = conn.execute(
            """
            SELECT user_id FROM user_broker_accounts
            WHERE broker='zerodha'
              AND status='active'
              AND token_expires_at <= ?
            """,
            (now_iso,),
        ).fetchall()
        user_ids = [r["user_id"] for r in rows]

        if user_ids:
            conn.execute(
                """
                UPDATE user_broker_accounts
                SET status='expired'
                WHERE broker='zerodha'
                  AND status='active'
                  AND token_expires_at <= ?
                """,
                (now_iso,),
            )
            conn.commit()
            logger.info("Flagged %d expired Zerodha token(s).", len(user_ids))
    finally:
        conn.close()
    return user_ids


def invalidate_caches(user_ids: list[str]) -> None:
    if not user_ids:
        return
    try:
        from services.portfolio.sync import invalidate_holdings_cache
        for uid in user_ids:
            invalidate_holdings_cache(uid)
    except Exception as exc:
        logger.warning("Cache invalidation failed: %s", exc)


def send_reauth_push(user_ids: list[str]) -> None:
    """Send a OneSignal push to each affected user_id."""
    if not user_ids:
        return

    app_id = os.getenv("ONESIGNAL_APP_ID", "")
    api_key = os.getenv("ONESIGNAL_API_KEY", "")
    if not app_id or not api_key:
        logger.info(
            "OneSignal not configured (ONESIGNAL_APP_ID / ONESIGNAL_API_KEY missing). "
            "Skipping push for %d user(s).", len(user_ids)
        )
        return

    try:
        import urllib.request
        import json as _json

        payload = _json.dumps({
            "app_id": app_id,
            "include_external_user_ids": user_ids,
            "channel_for_external_user_ids": "push",
            "headings": {"en": "Stoxy — Reconnect required"},
            "contents": {
                "en": "Your Zerodha session has expired. Tap to reconnect and keep your portfolio in sync."
            },
            "url": f"{os.getenv('DASHBOARD_ORIGIN', 'https://app.stoxy.in')}/connect",
        }).encode("utf-8")

        req = urllib.request.Request(
            "https://onesignal.com/api/v1/notifications",
            data=payload,
            headers={
                "Authorization": f"Basic {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read()
            logger.info("OneSignal push sent to %d user(s). Response: %s", len(user_ids), body[:200])
    except Exception as exc:
        logger.error("OneSignal push failed: %s", exc)


def main() -> None:
    expired_users = flag_expired()
    invalidate_caches(expired_users)
    send_reauth_push(expired_users)

    if not expired_users:
        logger.info("No expired tokens found.")
    sys.exit(0)


if __name__ == "__main__":
    main()
