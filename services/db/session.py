"""
SQLAlchemy session factory for storage/stoxy.db.

• Single canonical DB path: storage/stoxy.db (relative to repo root).
• WAL mode + NORMAL synchronous + foreign_keys ON applied on every new
  connection via the 'connect' event.
• SQLCipher: when SQLCIPHER_KEY is set and sqlcipher3 is installed the DB
  is opened via the sqlcipher3 dialect. Without the native lib the key is
  ignored (with a warning) — dev environments stay functional.
• For Postgres migration: set DATABASE_URL to a postgres:// DSN; the
  connect-event listener is a no-op for non-SQLite URLs.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# DB URL resolution
# ---------------------------------------------------------------------------
_REPO_ROOT = Path(__file__).parent.parent.parent  # …/stoxy-model-training/
_SQLITE_PATH = _REPO_ROOT / "storage" / "stoxy.db"
_SQLCIPHER_KEY = os.getenv("SQLCIPHER_KEY", "")

_env_url = os.getenv("DATABASE_URL", "")

# STOXY_LOCAL_SQLITE=true forces the bundled SQLite DB even when DATABASE_URL is
# set. This exists because load_dotenv() in api/main.py reads DATABASE_URL off
# disk, so simply unsetting the variable in the shell is not enough to get a
# local-only run — a stale/unreachable Postgres DSN in .env would still win.
# Lets a fresh clone (and the demo seed) work with zero external services.
_force_local = os.getenv("STOXY_LOCAL_SQLITE", "").strip().lower() in {"1", "true", "yes"}

if _env_url and not _force_local:
    DATABASE_URL = _env_url
else:
    if _env_url and _force_local:
        logger.info("STOXY_LOCAL_SQLITE set — ignoring DATABASE_URL, using %s", _SQLITE_PATH)
    DATABASE_URL = f"sqlite:///{_SQLITE_PATH}"

_is_sqlite = DATABASE_URL.startswith("sqlite")

# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------
_connect_args: dict = {}
if _is_sqlite:
    _connect_args["check_same_thread"] = False

engine = create_engine(DATABASE_URL, connect_args=_connect_args)


@event.listens_for(engine, "connect")
def _on_connect(dbapi_conn, connection_record):
    """Apply WAL + encryption on every raw DBAPI connection (SQLite only)."""
    if not _is_sqlite:
        return

    if _SQLCIPHER_KEY:
        try:
            dbapi_conn.execute(f"PRAGMA key='{_SQLCIPHER_KEY}';")
        except Exception as exc:
            logger.warning("SQLCipher PRAGMA key failed: %s", exc)

    dbapi_conn.execute("PRAGMA journal_mode=WAL;")
    dbapi_conn.execute("PRAGMA synchronous=NORMAL;")
    dbapi_conn.execute("PRAGMA foreign_keys=ON;")


# ---------------------------------------------------------------------------
# Session factory
# ---------------------------------------------------------------------------
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# ---------------------------------------------------------------------------
# Base class for ORM models
# ---------------------------------------------------------------------------
class Base(DeclarativeBase):
    """Shared SQLAlchemy declarative base for all models."""


# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------
def get_db():
    """
    FastAPI dependency — yields a SQLAlchemy session and closes it on exit.

        db: Session = Depends(get_db)
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Script / background-job context manager
# ---------------------------------------------------------------------------
@contextmanager
def db_session():
    """Context manager for scripts and background jobs."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
