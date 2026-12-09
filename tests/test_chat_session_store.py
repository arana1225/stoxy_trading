"""Chat read endpoints must read from the SAME store the writes go to.

Regression guard for the split-brain bug: _persist_session writes via SessionLocal
(which honours DATABASE_URL → Postgres in prod), but the chat read router had a
hardcoded raw-sqlite connection to storage/stoxy.db. Result: chats saved to
Postgres, sidebar read from SQLite → always empty.

Hermetic: SessionLocal is repointed at a temp SQLite DB; the test asserts the
endpoints read from it. No Postgres, no real storage/stoxy.db.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


class _FakeUser:
    def __init__(self, uid: str) -> None:
        self.id = uid


class _FakeState:
    def __init__(self, uid: str) -> None:
        self.user = _FakeUser(uid)


class _FakeRequest:
    def __init__(self, uid: str) -> None:
        self.state = _FakeState(uid)


@pytest.fixture
def temp_session(tmp_path, monkeypatch):
    from services.db.models import AssistantSession
    import services.db.session as dbsession

    engine = create_engine(f"sqlite:///{tmp_path / 'chat.db'}")
    AssistantSession.__table__.create(bind=engine)
    TestSession = sessionmaker(bind=engine)
    monkeypatch.setattr(dbsession, "SessionLocal", TestSession)
    return TestSession


def _persist(TestSession, sid: str, uid: str, messages: list) -> None:
    from services.db.models import AssistantSession

    db = TestSession()
    try:
        now = dt.datetime.now(dt.timezone.utc)
        db.add(AssistantSession(
            id=sid, user_id=uid, mode="chat",
            messages=json.dumps(messages), tool_calls="[]",
            created_at=now, updated_at=now,
        ))
        db.commit()
    finally:
        db.close()


def test_list_sessions_reads_from_same_store_as_writes(temp_session):
    from api.routers import chat

    _persist(temp_session, "sess-1", "u1",
             [{"role": "user", "content": "what is my portfolio concentration?"}])

    out = chat.list_sessions(_FakeRequest("u1"))
    ids = [s["session_id"] for s in out["sessions"]]
    assert "sess-1" in ids, "chat read must come from the same DB the writes go to"
    assert out["sessions"][0]["preview"].startswith("what is my portfolio")


def test_list_sessions_scoped_to_user(temp_session):
    from api.routers import chat

    _persist(temp_session, "mine", "u1", [{"role": "user", "content": "mine"}])
    _persist(temp_session, "theirs", "u2", [{"role": "user", "content": "theirs"}])

    ids = [s["session_id"] for s in chat.list_sessions(_FakeRequest("u1"))["sessions"]]
    assert ids == ["mine"]


def test_get_session_reads_from_same_store_as_writes(temp_session):
    from api.routers import chat

    _persist(temp_session, "sess-2", "u1",
             [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}])

    out = chat.get_session("sess-2", _FakeRequest("u1"))
    assert out["session_id"] == "sess-2"
    assert len(out["messages"]) == 2
    assert out["messages"][1]["content"] == "hello"


def test_get_session_404_for_other_user(temp_session):
    from api.routers import chat
    from fastapi import HTTPException

    _persist(temp_session, "sess-3", "u1", [{"role": "user", "content": "x"}])
    with pytest.raises(HTTPException) as ei:
        chat.get_session("sess-3", _FakeRequest("u2"))
    assert ei.value.status_code == 404
