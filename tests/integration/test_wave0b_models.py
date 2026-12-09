"""Wave 0B — ORM model CRUD tests (cross-backend: SQLite default + Postgres via DATABASE_URL)."""
import datetime as dt
import json
import uuid

import pytest

from services.db.session import SessionLocal


# ---------------------------------------------------------------------------
# AssistantSession
# ---------------------------------------------------------------------------

def test_assistant_session_insert_and_read():
    from services.db.models import AssistantSession
    db = SessionLocal()
    sid = f"test-{uuid.uuid4()}"
    try:
        db.add(AssistantSession(
            id=sid,
            user_id="u-wave0b",
            mode="chat",
            messages=json.dumps([{"role": "user", "content": "hi"}]),
            tool_calls=json.dumps([]),
        ))
        db.commit()
        row = db.get(AssistantSession, sid)
        assert row is not None
        assert row.user_id == "u-wave0b"
        assert row.mode == "chat"
        msgs = json.loads(row.messages)
        assert msgs[0]["content"] == "hi"
    finally:
        db.query(AssistantSession).filter_by(id=sid).delete()
        db.commit()
        db.close()


def test_assistant_session_upsert_updates_messages():
    from services.db.models import AssistantSession
    db = SessionLocal()
    sid = f"test-{uuid.uuid4()}"
    try:
        db.add(AssistantSession(id=sid, user_id="u-wave0b", mode="chat",
                                messages="[]", tool_calls="[]"))
        db.commit()
        row = db.get(AssistantSession, sid)
        row.messages = json.dumps([{"role": "assistant", "content": "hello"}])
        row.updated_at = dt.datetime.now(dt.timezone.utc)
        db.commit()
        refreshed = db.get(AssistantSession, sid)
        assert "hello" in refreshed.messages
    finally:
        db.query(AssistantSession).filter_by(id=sid).delete()
        db.commit()
        db.close()


# ---------------------------------------------------------------------------
# ChatAuditLog
# ---------------------------------------------------------------------------

def test_chat_audit_log_insert_and_read():
    from services.db.models import ChatAuditLog
    db = SessionLocal()
    audit_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    try:
        db.add(ChatAuditLog(
            id=audit_id,
            session_id=sess_id,
            user_id="u-wave0b",
            message_index=0,
            model_id="claude-sonnet-4-6",
            router_intent="ticker_scoped",
            sources_consulted=json.dumps(["filing:001"]),
            citations=json.dumps(["c1"]),
            guard_actions=json.dumps([]),
            factor_scores=None,
            is_advice_check=0,
            response_sha256="abc123",
        ))
        db.commit()
        row = db.get(ChatAuditLog, audit_id)
        assert row is not None
        assert row.user_id == "u-wave0b"
        assert row.response_sha256 == "abc123"
        assert json.loads(row.sources_consulted) == ["filing:001"]
    finally:
        db.query(ChatAuditLog).filter_by(id=audit_id).delete()
        db.commit()
        db.close()


# ---------------------------------------------------------------------------
# LlmUsageLog
# ---------------------------------------------------------------------------

def test_llm_usage_log_insert_and_read():
    from services.db.models import LlmUsageLog
    db = SessionLocal()
    log_id = str(uuid.uuid4())
    try:
        db.add(LlmUsageLog(
            id=log_id,
            session_id=str(uuid.uuid4()),
            user_id="u-wave0b",
            provider="anthropic",
            model_id="claude-haiku-4-5",
            task="router",
            input_tokens=150,
            output_tokens=40,
            cost_inr=0.02,
        ))
        db.commit()
        row = db.get(LlmUsageLog, log_id)
        assert row is not None
        assert row.provider == "anthropic"
        assert row.input_tokens == 150
        assert row.cost_inr == pytest.approx(0.02, abs=1e-6)
    finally:
        db.query(LlmUsageLog).filter_by(id=log_id).delete()
        db.commit()
        db.close()


# ---------------------------------------------------------------------------
# UserProfile
# ---------------------------------------------------------------------------

def test_user_profile_insert_and_read():
    from services.db.models import UserProfile
    db = SessionLocal()
    uid = f"u-wave0b-{uuid.uuid4()}"
    try:
        db.add(UserProfile(
            user_id=uid,
            tier="pro",
            feature_flags=json.dumps({"chat_v2_lean_enabled": True}),
        ))
        db.commit()
        row = db.get(UserProfile, uid)
        assert row is not None
        assert row.tier == "pro"
        flags = json.loads(row.feature_flags)
        assert flags["chat_v2_lean_enabled"] is True
    finally:
        db.query(UserProfile).filter_by(user_id=uid).delete()
        db.commit()
        db.close()


def test_user_profile_feature_flag_defaults_false_when_absent():
    from services.db.models import UserProfile
    db = SessionLocal()
    uid = f"u-wave0b-{uuid.uuid4()}"
    try:
        db.add(UserProfile(user_id=uid, tier="free", feature_flags=None))
        db.commit()
        row = db.get(UserProfile, uid)
        flags = json.loads(row.feature_flags) if row.feature_flags else {}
        assert flags.get("factor_scores_beta", False) is False
    finally:
        db.query(UserProfile).filter_by(user_id=uid).delete()
        db.commit()
        db.close()
