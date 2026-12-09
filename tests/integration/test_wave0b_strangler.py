"""Wave 0B — characterization tests for strangled sqlite3 callers.

These lock in the observable behavior of _persist_session, _write_audit_log,
_check_feature_flag, and the chat.py session-count/load functions before and
after the strangler refactor. Tests run on the current DATABASE_URL backend.
"""
import json
import uuid

from services.db.session import SessionLocal


# ---------------------------------------------------------------------------
# _persist_session (orchestrator)
# ---------------------------------------------------------------------------

def test_persist_session_creates_row():
    from services.assistant.orchestrator import _persist_session
    from services.db.models import AssistantSession
    sid = f"orch-{uuid.uuid4()}"
    db = SessionLocal()
    try:
        _persist_session(sid, "u-orch-test", "chat",
                         [{"role": "user", "content": "test"}], [])
        row = db.get(AssistantSession, sid)
        assert row is not None
        assert row.user_id == "u-orch-test"
        msgs = json.loads(row.messages)
        assert msgs[0]["content"] == "test"
    finally:
        db.query(AssistantSession).filter_by(id=sid).delete()
        db.commit()
        db.close()


def test_persist_session_upserts_on_conflict():
    from services.assistant.orchestrator import _persist_session
    from services.db.models import AssistantSession
    sid = f"orch-{uuid.uuid4()}"
    db = SessionLocal()
    try:
        _persist_session(sid, "u-orch-test", "chat", [{"role": "user", "content": "first"}], [])
        _persist_session(sid, "u-orch-test", "chat", [{"role": "user", "content": "second"}], [])
        row = db.get(AssistantSession, sid)
        msgs = json.loads(row.messages)
        assert msgs[0]["content"] == "second"
    finally:
        db.query(AssistantSession).filter_by(id=sid).delete()
        db.commit()
        db.close()


# ---------------------------------------------------------------------------
# _write_audit_log (orchestrator)
# ---------------------------------------------------------------------------

def test_write_audit_log_creates_row():
    from services.assistant.orchestrator import _write_audit_log
    from services.db.models import ChatAuditLog
    sid = str(uuid.uuid4())
    db = SessionLocal()
    try:
        _write_audit_log(
            session_id=sid,
            user_id="u-audit-test",
            message_index=0,
            model_id="claude-sonnet-4-6",
            router_intent="ticker_scoped",
            sources_consulted=["filing:001"],
            citations=["c1"],
            guard_actions=[],
            factor_scores=None,
            is_advice_check=None,
            response_text="HDFC Q4 NIM was 3.4%.",
        )
        row = db.query(ChatAuditLog).filter_by(session_id=sid).first()
        assert row is not None
        assert row.user_id == "u-audit-test"
        assert len(row.response_sha256) == 64
        assert json.loads(row.sources_consulted) == ["filing:001"]
    finally:
        db.query(ChatAuditLog).filter_by(session_id=sid).delete()
        db.commit()
        db.close()


# ---------------------------------------------------------------------------
# _check_feature_flag (orchestrator)
# ---------------------------------------------------------------------------

def test_check_feature_flag_returns_false_when_user_absent():
    from services.assistant.orchestrator import _check_feature_flag
    result = _check_feature_flag(f"nonexistent-{uuid.uuid4()}", "factor_scores_beta")
    assert result is False


def test_check_feature_flag_returns_true_when_set():
    from services.assistant.orchestrator import _check_feature_flag
    from services.db.models import UserProfile
    uid = f"u-flag-{uuid.uuid4()}"
    db = SessionLocal()
    try:
        db.add(UserProfile(
            user_id=uid, tier="pro",
            feature_flags=json.dumps({"factor_scores_beta": True}),
        ))
        db.commit()
        assert _check_feature_flag(uid, "factor_scores_beta") is True
        assert _check_feature_flag(uid, "missing_flag") is False
    finally:
        db.query(UserProfile).filter_by(user_id=uid).delete()
        db.commit()
        db.close()


# ---------------------------------------------------------------------------
# chat.py session count + load
# ---------------------------------------------------------------------------

def test_count_total_sessions_starts_at_zero_for_new_user():
    from services.assistant.chat import _count_total_sessions
    uid = f"u-chat-{uuid.uuid4()}"
    assert _count_total_sessions(uid) == 0


def test_count_monthly_sessions_starts_at_zero_for_new_user():
    from services.assistant.chat import _count_monthly_sessions
    uid = f"u-chat-{uuid.uuid4()}"
    assert _count_monthly_sessions(uid) == 0


def test_load_history_returns_empty_for_unknown_session():
    from services.assistant.chat import _load_history
    assert _load_history(f"no-such-{uuid.uuid4()}", "any-user") == []


def test_load_history_returns_messages_for_known_session():
    from services.assistant.chat import _load_history
    from services.assistant.orchestrator import _persist_session
    from services.db.models import AssistantSession
    sid = f"chat-hist-{uuid.uuid4()}"
    uid = "u-chat-hist"
    db = SessionLocal()
    try:
        _persist_session(sid, uid, "chat", [{"role": "user", "content": "hello"}], [])
        msgs = _load_history(sid, uid)
        assert len(msgs) == 1
        assert msgs[0]["content"] == "hello"
    finally:
        db.query(AssistantSession).filter_by(id=sid).delete()
        db.commit()
        db.close()
