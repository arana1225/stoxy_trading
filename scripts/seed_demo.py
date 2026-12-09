"""Seed a self-contained demo portfolio into the local SQLite DB.

Lets a reviewer run the dashboard end-to-end with **no broker account, no API
keys and no network** — the holdings, watchlist and a little trade history that
the Mirror/Health/Portfolio surfaces read are written directly to
``storage/stoxy.db``.

    python -m scripts.seed_demo              # seed (idempotent)
    python -m scripts.seed_demo --reset      # wipe the demo user first

The demo user id matches the JWT dev-bypass identity (``dev-user-local``), so an
unauthenticated local request lands on exactly this portfolio.

Everything written here is synthetic. Prices are plausible NSE levels but are a
fixed snapshot, not live quotes — nothing in this file is market data.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# The seed is a local-only convenience: always target the bundled SQLite file,
# never a DATABASE_URL that might point at a shared/production Postgres.
os.environ["STOXY_LOCAL_SQLITE"] = "true"

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "storage" / "stoxy.db"

DEMO_USER = "dev-user-local"

# (symbol, qty, avg_price, last_price) — a deliberately imperfect portfolio:
# IT-heavy, one big loser, one large winner, so Health/Mirror have something
# real to say (concentration, drawdown, attribution) rather than a flat book.
DEMO_HOLDINGS = [
    ("TCS",        40,  3250.00, 2129.80),
    ("INFY",       75,  1480.00, 1065.45),
    ("HDFCBANK",  120,   640.00,  785.50),
    ("RELIANCE",   60,  1210.00, 1402.30),
    ("ITC",       200,   410.00,  438.75),
    ("ZOMATO",    300,   245.00,  198.40),
]

DEMO_WATCHLIST = ["LT", "MARUTI", "SUNPHARMA", "TATAMOTORS", "ICICIBANK"]


def _conn() -> sqlite3.Connection:
    if not DB_PATH.exists():
        sys.exit(
            f"No database at {DB_PATH}.\n"
            "Create it first:  python -m scripts.init_sqlite && "
            "python -m storage.migrations.runner"
        )
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys=ON;")
    return con


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def reset(con: sqlite3.Connection) -> None:
    """Remove every row this script creates, so re-seeding is clean."""
    for table in ("user_holdings_snapshot", "user_watchlist"):
        if _table_exists(con, table):
            con.execute(f"DELETE FROM {table} WHERE user_id = ?", (DEMO_USER,))
    con.commit()
    print(f"reset: cleared demo rows for {DEMO_USER}")


def seed_holdings(con: sqlite3.Connection) -> int:
    if not _table_exists(con, "user_holdings_snapshot"):
        print("skip: user_holdings_snapshot missing (run the migration runner)")
        return 0

    # Idempotent: one snapshot per symbol for the demo user.
    con.execute("DELETE FROM user_holdings_snapshot WHERE user_id = ?", (DEMO_USER,))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    rows = []
    for symbol, qty, avg_price, last_price in DEMO_HOLDINGS:
        pnl = round((last_price - avg_price) * qty, 2)
        # A small deterministic day-move so the UI is not uniformly flat.
        day_change = round(last_price * 0.004 * (1 if pnl >= 0 else -1), 2)
        rows.append((DEMO_USER, symbol, "NSE", qty, avg_price, last_price,
                     pnl, day_change, now))

    con.executemany(
        """INSERT INTO user_holdings_snapshot
           (user_id, symbol, exchange, quantity, avg_price, last_price,
            pnl, day_change, snapshot_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        rows,
    )
    con.commit()
    return len(rows)


def seed_watchlist(con: sqlite3.Connection) -> int:
    if not _table_exists(con, "user_watchlist"):
        print("skip: user_watchlist missing (run the migration runner)")
        return 0

    cols = {r[1] for r in con.execute("PRAGMA table_info(user_watchlist)")}
    con.execute("DELETE FROM user_watchlist WHERE user_id = ?", (DEMO_USER,))

    added = 0
    for sym in DEMO_WATCHLIST:
        # Schema has drifted across migrations; insert only the columns present.
        payload = {"user_id": DEMO_USER, "symbol": sym}
        if "created_at" in cols:
            payload["created_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        if "exchange" in cols:
            payload["exchange"] = "NSE"
        names = ", ".join(payload)
        marks = ", ".join("?" for _ in payload)
        try:
            con.execute(
                f"INSERT INTO user_watchlist ({names}) VALUES ({marks})",
                tuple(payload.values()),
            )
            added += 1
        except sqlite3.IntegrityError:
            pass  # already watched
    con.commit()
    return added


def main() -> int:
    ap = argparse.ArgumentParser(description="Seed the Stoxy demo portfolio.")
    ap.add_argument("--reset", action="store_true",
                    help="delete the demo user's rows before seeding")
    args = ap.parse_args()

    con = _conn()
    try:
        if args.reset:
            reset(con)

        n_hold = seed_holdings(con)
        n_watch = seed_watchlist(con)

        if n_hold == 0:
            # Printing a portfolio summary after writing nothing is worse than
            # failing: it looks like the seed worked.
            sys.exit(
                "\nSeed wrote no holdings — the schema is not ready.\n"
                "Apply the migrations first:\n"
                "    python -m storage.migrations.runner\n"
            )

        invested = sum(q * a for _, q, a, _ in DEMO_HOLDINGS)
        current = sum(q * l for _, q, _, l in DEMO_HOLDINGS)
        pnl = current - invested

        print(f"\nSeeded demo portfolio for user '{DEMO_USER}':")
        print(f"  holdings : {n_hold}")
        print(f"  watchlist: {n_watch}")
        print(f"  invested : Rs {invested:,.0f}")
        print(f"  current  : Rs {current:,.0f}")
        print(f"  P&L      : Rs {pnl:+,.0f} ({pnl / invested * 100:+.1f}%)")
        print(f"\nDB: {DB_PATH}")
        print("Start the API with STOXY_LOCAL_SQLITE=true to read this data.")
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
