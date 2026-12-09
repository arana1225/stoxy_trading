"""_ensure_additive_columns must add a missing column to a PRE-EXISTING table.

This is the mechanism that lands `assistant_sessions.title` in prod Postgres:
create_all() only makes missing *tables*, and the storage/migrations SQLite
runner would only patch SQLite (split-brain). So the additive-column reconciler
must ALTER the live table in place — idempotently, on whatever engine is bound.
"""
from __future__ import annotations

from sqlalchemy import create_engine, inspect, text


def _legacy_assistant_sessions(engine) -> None:
    """Create the assistant_sessions table WITHOUT `title` (pre-rename schema)."""
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE assistant_sessions ("
            "id TEXT PRIMARY KEY, user_id TEXT, mode TEXT, "
            "messages TEXT, tool_calls TEXT, created_at TEXT, updated_at TEXT)"
        ))


def test_ensure_adds_missing_title_column(tmp_path, monkeypatch):
    import services.db as sdb

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    _legacy_assistant_sessions(engine)
    monkeypatch.setattr(sdb, "engine", engine)

    cols_before = {c["name"] for c in inspect(engine).get_columns("assistant_sessions")}
    assert "title" not in cols_before

    sdb._ensure_additive_columns()

    cols_after = {c["name"] for c in inspect(engine).get_columns("assistant_sessions")}
    assert "title" in cols_after


def test_ensure_is_idempotent(tmp_path, monkeypatch):
    import services.db as sdb

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    _legacy_assistant_sessions(engine)
    monkeypatch.setattr(sdb, "engine", engine)

    sdb._ensure_additive_columns()
    # Second call must not raise (column already present).
    sdb._ensure_additive_columns()

    cols = {c["name"] for c in inspect(engine).get_columns("assistant_sessions")}
    assert "title" in cols


def test_ensure_skips_absent_table(tmp_path, monkeypatch):
    """No assistant_sessions table at all ⇒ ensure is a silent no-op (create_all
    would have made it fresh with the column)."""
    import services.db as sdb

    engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    monkeypatch.setattr(sdb, "engine", engine)

    sdb._ensure_additive_columns()  # must not raise
    assert "assistant_sessions" not in set(inspect(engine).get_table_names())
