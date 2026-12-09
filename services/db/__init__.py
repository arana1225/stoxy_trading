# auto-generated __init__.py
import logging

from sqlalchemy import inspect as _sa_inspect, text as _sa_text

from .session import db_session, Base, engine, DATABASE_URL
import services.db.models  # ensure models are registered

logger = logging.getLogger(__name__)

_IS_POSTGRES = DATABASE_URL.startswith("postgresql")

# Additive columns that post-date a table's original CREATE. create_all() only
# creates missing *tables*, never missing *columns*, and these ORM tables are
# NOT managed by the storage/migrations SQLite runner (that runner writes to
# storage/stoxy.db directly, which diverges from SessionLocal when DATABASE_URL
# points at Postgres — the documented split-brain). So additive columns are
# reconciled against the live engine here: idempotent and dialect-agnostic, so
# it patches whichever DB SessionLocal actually uses.
_ADDITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "assistant_sessions": {"title": "VARCHAR(200)"},
}


def _ensure_additive_columns() -> None:
    """Add any missing additive columns to already-existing tables (best-effort)."""
    try:
        inspector = _sa_inspect(engine)
        existing_tables = set(inspector.get_table_names())
    except Exception as exc:  # pragma: no cover - inspection failure is non-fatal
        logger.warning("column-ensure: could not inspect schema: %s", exc)
        return

    for table, columns in _ADDITIVE_COLUMNS.items():
        if table not in existing_tables:
            continue  # create_all made it fresh — already has these columns
        try:
            present = {c["name"] for c in inspector.get_columns(table)}
        except Exception as exc:  # pragma: no cover
            logger.warning("column-ensure: cannot read columns of %s: %s", table, exc)
            continue
        for col, ddl_type in columns.items():
            if col in present:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(_sa_text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl_type}"))
                logger.info("column-ensure: added %s.%s", table, col)
            except Exception as exc:  # pragma: no cover
                logger.warning("column-ensure: ALTER %s ADD %s failed: %s", table, col, exc)


def init_db() -> None:
    """Create schema for all ORM models.

    On Postgres the pgvector extension must exist before create_all can
    succeed for tables with vector columns; those tables are managed by
    Alembic migrations instead. We skip doc_chunks here so the app starts
    cleanly even before the Wave 0B.W3 migration has been applied.
    """
    if _IS_POSTGRES:
        from services.db.models import DocChunk
        tables_to_skip = {DocChunk.__table__}
        tables = [t for t in Base.metadata.sorted_tables if t not in tables_to_skip]
        Base.metadata.create_all(bind=engine, tables=tables)
    else:
        Base.metadata.create_all(bind=engine)
    _ensure_additive_columns()


# Initialize schema on import so feedback and prediction logging can create missing
# tables. Best-effort by design: schema bootstrap is a convenience, never a startup
# gate. An unreachable DB (dead DATABASE_URL host, Postgres not running, offline
# clone) must degrade to a warning rather than make `import api.main` — and so every
# route, test and CLI entrypoint — raise OperationalError at import time.
try:
    init_db()
except Exception as exc:  # pragma: no cover - depends on ambient DB availability
    logger.warning(
        "init_db() skipped at import: %s: %s. Schema bootstrap did not run; the app "
        "will start but DB-backed routes will fail until the database is reachable. "
        "For a zero-config local run, unset DATABASE_URL to use the bundled SQLite DB.",
        type(exc).__name__,
        exc,
    )

__all__ = ["db_session", "Base", "engine", "models", "init_db"]
