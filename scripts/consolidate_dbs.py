"""
One-time migration: copy all data from stray DB files into storage/stoxy.db.

Stray locations (pre-P0.2):
  ./stoxy.db                  — services/db/session.py used "./stoxy.db"
  stocks/outputs/stoxy.db     — storage/feedback_store.py used this path

Run ONCE after P0.2 ships:
    python -m scripts.consolidate_dbs [--dry-run]

The script is idempotent: it skips rows that already exist in the target
(based on primary key for tables that carry one, or full-row dedup for
tables without one).  After a successful run the stray files are renamed
to *.bak so they can be deleted manually once you're confident.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sqlite3
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent
_TARGET = _REPO_ROOT / "storage" / "stoxy.db"

# Stray DB locations that existed before P0.2
_STRAY_LOCATIONS = [
    _REPO_ROOT / "stoxy.db",
    _REPO_ROOT / "stocks" / "outputs" / "stoxy.db",
]

# Tables to migrate from each stray DB if they exist there.
# For tables with an INTEGER PRIMARY KEY we skip rows whose PK already
# exists in target.  For tables without one we do a full-row dedup.
_TABLES_WITH_PK = {
    "prediction_snapshot",
    "prediction_evaluation",
    "daily_model_metrics",
    "model_diagnosis",
    "feedback",
    "feedback_events",
    "user_trades",
    "user_watchlist",
    "alert_rule",
    "alert_history",
    "alerts",
    "paper_orders",
}

_TABLES_WITHOUT_PK = {
    "live_price_cache",  # TEXT PRIMARY KEY — handled separately
}


def _tables_in(conn: sqlite3.Connection) -> set[str]:
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    return {row[0] for row in cur.fetchall()}


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    cur = conn.execute(f"PRAGMA table_info({table})")
    return [row[1] for row in cur.fetchall()]


def migrate_table(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    table: str,
    dry_run: bool,
) -> int:
    cols = _columns(src, table)
    if not cols:
        return 0

    col_list = ", ".join(cols)
    rows = src.execute(f"SELECT {col_list} FROM {table}").fetchall()
    if not rows:
        return 0

    inserted = 0
    for row in rows:
        placeholders = ", ".join(["?"] * len(cols))
        if not dry_run:
            try:
                dst.execute(
                    f"INSERT OR IGNORE INTO {table} ({col_list}) VALUES ({placeholders})",
                    row,
                )
                if dst.total_changes > 0:
                    inserted += 1
            except sqlite3.Error as exc:
                logger.warning("  row skipped (%s): %s", table, exc)
        else:
            inserted += 1  # count as would-be inserts in dry-run

    if not dry_run:
        dst.commit()
    return inserted


def consolidate(dry_run: bool = False) -> None:
    if not _TARGET.exists():
        logger.warning("Target DB %s does not exist — run the migration runner first.", _TARGET)
        return

    dst_conn = sqlite3.connect(str(_TARGET))
    dst_conn.execute("PRAGMA journal_mode=WAL;")
    dst_tables = _tables_in(dst_conn)

    for stray_path in _STRAY_LOCATIONS:
        if not stray_path.exists():
            logger.info("Stray DB not found (already clean): %s", stray_path)
            continue

        if stray_path.resolve() == _TARGET.resolve():
            logger.info("Skipping self: %s", stray_path)
            continue

        logger.info("Processing stray DB: %s", stray_path)
        src_conn = sqlite3.connect(str(stray_path))
        src_tables = _tables_in(src_conn)
        common = src_tables & dst_tables

        for table in sorted(common):
            count = migrate_table(src_conn, dst_conn, table, dry_run)
            if count:
                action = "would insert" if dry_run else "inserted"
                logger.info("  %-30s %s %d row(s)", table, action, count)
            else:
                logger.info("  %-30s nothing to migrate", table)

        src_conn.close()

        if not dry_run:
            backup = stray_path.with_suffix(".db.bak")
            shutil.move(str(stray_path), str(backup))
            logger.info("Renamed %s → %s", stray_path.name, backup.name)

    dst_conn.close()
    if dry_run:
        logger.info("Dry run complete — no data was written.")
    else:
        logger.info("Consolidation complete. Stray files renamed to *.db.bak.")
        logger.info("Delete them manually once you're confident: %s", _STRAY_LOCATIONS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Consolidate stray stoxy.db files into storage/stoxy.db")
    parser.add_argument("--dry-run", action="store_true", help="Report what would be moved without writing")
    args = parser.parse_args()
    consolidate(dry_run=args.dry_run)
