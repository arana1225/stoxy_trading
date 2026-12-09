"""Rename + delete for chat sessions (Claude/ChatGPT-style sidebar actions).

Both endpoints are ownership-scoped: a user can only rename/delete their own
`mode="chat"` sessions. Writes go through the SAME SessionLocal store the reads
use (no split-brain). Hermetic: SessionLocal is repointed at a temp SQLite DB.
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


def _persist(TestSession, sid: str, uid: str, messages: list, mode: str = "chat") -> None:
    from services.db.models import AssistantSession

    db = TestSession()
    try:
        now = dt.datetime.now(dt.timezone.utc)
        db.add(AssistantSession(
            id=sid, user_id=uid, mode=mode,
            messages=json.dumps(messages), tool_calls="[]",
            created_at=now, updated_at=now,
        ))
        db.commit()
    finally:
        db.close()


def _rename_body(title: str):
    from api.routers.chat import RenameSessionRequest
    return RenameSessionRequest(title=title)


# ---------------------------------------------------------------------------
# Rename
# ---------------------------------------------------------------------------

def test_rename_sets_title_and_persists(temp_session):
    from api.routers import chat

    _persist(temp_session, "s1", "u1", [{"role": "user", "content": "hi there"}])

    out = chat.rename_session("s1", _rename_body("My portfolio deep-dive"), _FakeRequest("u1"))
    assert out["session_id"] == "s1"
    assert out["title"] == "My portfolio deep-dive"

    # Re-read: the new title comes back in the list.
    listed = chat.list_sessions(_FakeRequest("u1"))["sessions"]
    assert listed[0]["title"] == "My portfolio deep-dive"


def test_rename_trims_whitespace_and_caps_length(temp_session):
    from api.routers import chat

    _persist(temp_session, "s2", "u1", [{"role": "user", "content": "x"}])

    out = chat.rename_session("s2", _rename_body("   Padded name   "), _FakeRequest("u1"))
    assert out["title"] == "Padded name"

    long = "A" * 400
    capped = chat.rename_session("s2", _rename_body(long), _FakeRequest("u1"))
    assert len(capped["title"]) == 200


def test_rename_rejects_empty_title(temp_session):
    from api.routers import chat
    from fastapi import HTTPException

    _persist(temp_session, "s3", "u1", [{"role": "user", "content": "x"}])

    with pytest.raises(HTTPException) as ei:
        chat.rename_session("s3", _rename_body("    "), _FakeRequest("u1"))
    assert ei.value.status_code == 400


def test_rename_404_for_other_user(temp_session):
    from api.routers import chat
    from fastapi import HTTPException

    _persist(temp_session, "s4", "u1", [{"role": "user", "content": "x"}])

    with pytest.raises(HTTPException) as ei:
        chat.rename_session("s4", _rename_body("hijack"), _FakeRequest("u2"))
    assert ei.value.status_code == 404

    # Untouched for the real owner.
    listed = chat.list_sessions(_FakeRequest("u1"))["sessions"]
    assert listed[0]["title"] is None


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------

def test_delete_removes_session(temp_session):
    from api.routers import chat
    from fastapi import HTTPException

    _persist(temp_session, "d1", "u1", [{"role": "user", "content": "x"}])

    out = chat.delete_session("d1", _FakeRequest("u1"))
    assert out["deleted"] is True

    assert chat.list_sessions(_FakeRequest("u1"))["sessions"] == []
    with pytest.raises(HTTPException) as ei:
        chat.get_session("d1", _FakeRequest("u1"))
    assert ei.value.status_code == 404


def test_delete_404_for_other_user_and_row_survives(temp_session):
    from api.routers import chat
    from fastapi import HTTPException

    _persist(temp_session, "d2", "u1", [{"role": "user", "content": "x"}])

    with pytest.raises(HTTPException) as ei:
        chat.delete_session("d2", _FakeRequest("u2"))
    assert ei.value.status_code == 404

    # Still there for the real owner.
    ids = [s["session_id"] for s in chat.list_sessions(_FakeRequest("u1"))["sessions"]]
    assert "d2" in ids


# ---------------------------------------------------------------------------
# list_sessions surfaces title
# ---------------------------------------------------------------------------

def test_list_sessions_title_is_null_before_rename(temp_session):
    from api.routers import chat

    _persist(temp_session, "n1", "u1", [{"role": "user", "content": "untitled chat"}])

    s = chat.list_sessions(_FakeRequest("u1"))["sessions"][0]
    assert s["title"] is None
    assert s["preview"].startswith("untitled chat")
