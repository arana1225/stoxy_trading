"""
P1.3 — Forward Accumulation (daily EOD job).

Pulls today's filled trades from Kite for every active Zerodha account
and appends them to user_trade_history (source='api_accumulation').

Dedup strategy:
  - UNIQUE partial index on (user_id, broker_trade_id) handles the happy path.
  - INSERT OR IGNORE → SELECT changes() counts genuine inserts.
  - On a genuine insert, any postback row for the same broker_order_id is
    deleted (postback is superseded once we have the authoritative trade record).

Run:  python -m scripts.accumulate_trades [--user <supabase_user_id>]
Cron: 15:50 IST daily (market close + 20-min settlement buffer).
"""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"


# ---------------------------------------------------------------------------
# DB helper (mirrors the pattern in api/routers/portfolio.py)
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
# Account loading
# ---------------------------------------------------------------------------

def _load_active_accounts(conn: sqlite3.Connection, user_id: str | None = None) -> list[dict]:
    """Return all active Zerodha accounts (optionally filtered to one user)."""
    q = "SELECT id, user_id, broker_user_id FROM user_broker_accounts WHERE broker='zerodha' AND status='active'"
    params: list = []
    if user_id:
        q += " AND user_id=?"
        params.append(user_id)
    return [dict(r) for r in conn.execute(q, params).fetchall()]


# ---------------------------------------------------------------------------
# Per-account accumulation
# ---------------------------------------------------------------------------

def _accumulate_for_account(conn: sqlite3.Connection, account: dict) -> tuple[int, int]:
    """
    Pull today's trades for one account and upsert into user_trade_history.
    Returns (inserted, skipped).
    """
    from services.broker.zerodha.token_vault import ZerodhaTokenVault
    from services.broker.zerodha.client import ZerodhaClient

    supabase_user_id: str = account["user_id"]
    account_db_id: int = account["id"]

    # Load token — vault.load() takes our Supabase user_id, not broker_user_id
    vault = ZerodhaTokenVault()
    bundle = vault.load(supabase_user_id)
    if bundle is None:
        logger.warning("No active token for user_id=%s — skipping.", supabase_user_id)
        return 0, 0

    client = ZerodhaClient(token_bundle=bundle)

    try:
        trades = client.get_trades()
    except Exception as exc:
        logger.warning(
            "get_trades() failed for user_id=%s account_id=%s: %s",
            supabase_user_id, account_db_id, exc,
        )
        return 0, 0

    inserted = 0
    skipped = 0

    for t in trades:
        trade_ts = (
            t.trade_ts.isoformat()
            if hasattr(t.trade_ts, "isoformat")
            else str(t.trade_ts)
        )
        broker_trade_id = str(t.trade_id) if t.trade_id else None
        broker_order_id = str(t.order_id) if t.order_id else None
        side = "buy" if str(t.transaction_type).upper() == "BUY" else "sell"

        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO user_trade_history
                  (user_id, broker_account_id, broker_trade_id, broker_order_id,
                   symbol, exchange, side, quantity, price, trade_ts,
                   brokerage, stt, stamp_duty, gst, other_charges, source)
                VALUES (?,?,?,?,?,?,?,?,?,?,0,0,0,0,0,'api_accumulation')
                """,
                (
                    supabase_user_id, account_db_id,
                    broker_trade_id, broker_order_id,
                    t.symbol, t.exchange,
                    side, float(t.quantity), float(t.price), trade_ts,
                ),
            )
            changed = conn.execute("SELECT changes()").fetchone()[0]
            if changed > 0:
                # Delete any postback row for the same order — accumulation is canonical
                if broker_order_id:
                    conn.execute(
                        "DELETE FROM user_trade_history "
                        "WHERE user_id=? AND broker_order_id=? AND source='postback'",
                        (supabase_user_id, broker_order_id),
                    )
                inserted += 1
            else:
                skipped += 1

        except Exception as exc:
            logger.error("Insert failed trade_id=%s: %s", t.trade_id, exc)
            skipped += 1

    conn.commit()
    logger.info(
        "account_id=%s user=%s: inserted=%d skipped=%d",
        account_db_id, supabase_user_id, inserted, skipped,
    )
    return inserted, skipped


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run(user_id: str | None = None) -> None:
    conn = _db_conn()
    accounts = _load_active_accounts(conn, user_id)

    if not accounts:
        logger.info(
            "No active Zerodha accounts found%s.",
            f" for user {user_id}" if user_id else "",
        )
        conn.close()
        return

    total_inserted = total_skipped = 0
    for account in accounts:
        ins, skip = _accumulate_for_account(conn, account)
        total_inserted += ins
        total_skipped += skip

    conn.close()
    logger.info(
        "Accumulation complete: total_inserted=%d total_skipped=%d",
        total_inserted, total_skipped,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EOD trade accumulation job (P1.3).")
    parser.add_argument("--user", default=None, help="Limit to one Supabase user_id.")
    args = parser.parse_args()
    run(user_id=args.user)
