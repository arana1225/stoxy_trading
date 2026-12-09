"""
Idempotent, ordered migration runner for storage/stoxy.db.

Usage:
    from storage.migrations.runner import run_migrations
    run_migrations()          # applies all pending migrations in order
    run_migrations(db_path)   # explicit path override
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

_MIGRATIONS_DIR = Path(__file__).parent
_DEFAULT_DB = Path(__file__).parent.parent / "stoxy.db"

_SCHEMA_TABLE = """
CREATE TABLE IF NOT EXISTS _migration_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    filename   TEXT    NOT NULL UNIQUE,
    applied_at TEXT    NOT NULL DEFAULT (datetime('now'))
);
"""

_MIGRATION_FILE_RE = re.compile(r"^(\d+)_.+\.sql$")


def _list_migration_files() -> list[Path]:
    """Return .sql migration files sorted by their numeric prefix."""
    files = [
        f for f in _MIGRATIONS_DIR.glob("*.sql")
        if _MIGRATION_FILE_RE.match(f.name)
    ]
    return sorted(files, key=lambda p: int(_MIGRATION_FILE_RE.match(p.name).group(1)))  # type: ignore[union-attr]


def run_migrations(db_path: str | Path | None = None) -> None:
    """Apply all pending migrations in order. Safe to call multiple times."""
    path = Path(db_path) if db_path else _DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = _open(path)
    try:
        _bootstrap(conn)
        applied = _applied_set(conn)

        for mf in _list_migration_files():
            if mf.name in applied:
                logger.debug("migration already applied: %s", mf.name)
                continue

            sql = mf.read_text(encoding="utf-8")
            logger.info("applying migration: %s", mf.name)
            _exec_script(conn, sql)
            conn.execute(
                "INSERT INTO _migration_history (filename) VALUES (?)", (mf.name,)
            )
            conn.commit()
            logger.info("migration applied: %s", mf.name)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _open(path: Path) -> sqlite3.Connection:
    """Open connection with WAL and correct encryption if key is set."""
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3
            conn = sqlcipher3.connect(str(path))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(path))
    except ImportError:
        if key:
            logger.warning(
                "SQLCIPHER_KEY is set but sqlcipher3 is not installed — "
                "opening unencrypted. Install sqlcipher3 before production."
            )
        conn = sqlite3.connect(str(path))

    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


def _bootstrap(conn: sqlite3.Connection) -> None:
    conn.execute(_SCHEMA_TABLE)
    conn.commit()


def _applied_set(conn: sqlite3.Connection) -> set[str]:
    cur = conn.execute("SELECT filename FROM _migration_history")
    return {row[0] for row in cur.fetchall()}


def _exec_script(conn: sqlite3.Connection, sql: str) -> None:
    """Execute a multi-statement SQL script via executescript."""
    conn.executescript(sql)


# ---------------------------------------------------------------------------
# CLI entrypoint
#
# `python -m storage.migrations.runner` is the documented setup step, but
# importing this module never ran anything and the progress logs are INFO-level
# (silent by default), so the command appeared to succeed while applying
# nothing. Run the migrations and report what happened on stdout.
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Apply pending SQLite migrations.")
    ap.add_argument("--db", default=None, help=f"DB path (default: {_DEFAULT_DB})")
    ap.add_argument("-v", "--verbose", action="store_true", help="show per-migration logs")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(message)s",
    )

    path = Path(args.db) if args.db else _DEFAULT_DB
    before = set()
    if path.exists():
        conn = _open(path)
        try:
            _bootstrap(conn)
            before = _applied_set(conn)
        finally:
            conn.close()

    run_migrations(path)

    conn = _open(path)
    try:
        after = _applied_set(conn)
    finally:
        conn.close()

    newly = sorted(after - before)
    if newly:
        print(f"Applied {len(newly)} migration(s) to {path}:")
        for name in newly:
            print(f"  + {name}")
    else:
        print(f"No pending migrations — {path} is up to date ({len(after)} applied).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
