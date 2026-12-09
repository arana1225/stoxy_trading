"""Tier-gating invariants (INV-TIER-001 through INV-TIER-MONTHLY-CAP).

HTTP-level 403 tier enforcement is planned per the Stoxy tier table (CLAUDE.md)
but not yet wired to router Depends() in most routes — those are marked xfail so
the invariant stays tracked. What IS implemented: the chat service tier_required
response field (INV-TIER-CHAT) and the monthly-cap model downgrade (INV-TIER-MONTHLY-CAP).
"""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.invariant, pytest.mark.integration]

# ---------------------------------------------------------------------------
# HTTP-level 403 tier gates (xfail — not yet enforced in routers)
# ---------------------------------------------------------------------------

_TIER_BLOCKED_FREE = [
    ("INV-TIER-001", "/strategies", "free"),
    ("INV-TIER-002", "/scenarios/RELIANCE/5", "free"),
    ("INV-TIER-003", "/risk/size/RELIANCE", "free"),
    ("INV-TIER-004", "/mirror", "free"),
    ("INV-TIER-005", "/coach/session", "free"),
    ("INV-TIER-006", "/journal", "free"),
]

_TIER_BLOCKED_PRO_PLUS = [
    ("INV-TIER-008a", "/predict/RELIANCE", "free"),
    ("INV-TIER-008b", "/predict/RELIANCE", "pro"),
    ("INV-TIER-008c", "/targeted/RELIANCE", "free"),
    ("INV-TIER-008d", "/targeted/RELIANCE", "pro"),
]


@pytest.mark.xfail(
    reason="HTTP-level 403 tier gating not yet wired in router Depends(); "
    "invariant tracked pending P1.13 tier enforcement implementation.",
    strict=False,
)
@pytest.mark.parametrize("inv_id,path,tier", _TIER_BLOCKED_FREE)
def test_free_tier_blocked_http_403(inv_id, path, tier, valid_jwt, dev_bypass_env):
    """INV-TIER-001..006: Free-tier requests to pro-gated routes return HTTP 403.

    Currently xfail — routers do not yet check JWT tier; they require auth only.
    When P1.13 implements Depends(require_tier('pro')), these should flip to xpass.
    """
    import httpx
    from api.main import app

    token = valid_jwt(tier=tier)
    with httpx.Client(app=app, base_url="http://test") as client:
        resp = client.get(path, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403, (
        f"{inv_id}: expected 403 for tier={tier!r} on {path}, got {resp.status_code}"
    )


@pytest.mark.xfail(
    reason="HTTP-level 403 tier gating not yet wired for Pro+ routes.",
    strict=False,
)
@pytest.mark.parametrize("inv_id,path,tier", _TIER_BLOCKED_PRO_PLUS)
def test_pro_plus_only_routes_block_lower_tiers(inv_id, path, tier, valid_jwt, dev_bypass_env):
    """INV-TIER-008: /predict/* and /targeted/* are Pro+ only; free and pro get 403.

    Currently xfail — predict.py router has no tier Depends().
    """
    import httpx
    from api.main import app

    token = valid_jwt(tier=tier)
    with httpx.Client(app=app, base_url="http://test") as client:
        resp = client.get(path, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403, (
        f"{inv_id}: expected 403 for tier={tier!r} on {path}, got {resp.status_code}"
    )


@pytest.mark.xfail(
    reason="F&O passive info tier gating (INV-TIER-007) not yet implemented.",
    strict=False,
)
def test_fno_passive_info_blocked_below_pro_plus(valid_jwt, dev_bypass_env):
    """INV-TIER-007: F&O passive info endpoints are Pro+ only."""
    import httpx
    from api.main import app

    token = valid_jwt(tier="free")
    with httpx.Client(app=app, base_url="http://test") as client:
        resp = client.get("/fno/", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# INV-TIER-CHAT: chat service trial-gate logic (unit — service layer)
# ---------------------------------------------------------------------------


class TestINVTIERCHAT_ChatTrialGate:
    """INV-TIER-CHAT: FREE_TRIAL_LIMIT restricts only NEW sessions.

    Existing session_id continues regardless of tier. Verified directly
    against the service function (not HTTP) so no DB side-effects.
    """

    def test_free_trial_limit_constant(self):
        """_FREE_TRIAL_LIMIT == 3 exactly."""
        from services.assistant.chat import _FREE_TRIAL_LIMIT
        assert _FREE_TRIAL_LIMIT == 3, (
            f"INV-TIER-CHAT: expected FREE_TRIAL_LIMIT=3, got {_FREE_TRIAL_LIMIT}"
        )

    def test_new_session_blocked_after_limit(self, monkeypatch):
        """A free-tier user who has used all trial slots is blocked on new sessions."""
        from services.assistant import chat as chat_mod

        def _fake_count_total(user_id: str) -> int:
            return 3  # exhausted

        monkeypatch.setattr(chat_mod, "_count_total_sessions", _fake_count_total)

        result = chat_mod.send_message(
            user_id="u-free",
            user_message="hello",
            session_id=None,
            tier="free",
        )
        assert result["tier_required"] is True, "Expected tier_required=True when trial exhausted"
        assert result["session_id"] is None

    def test_existing_session_continues_despite_exhausted_trial(self, monkeypatch):
        """An existing session_id bypasses the trial-slot counter regardless of tier."""
        import uuid
        from services.assistant import chat as chat_mod
        from services.db.session import SessionLocal
        from services.db.models import AssistantSession

        ses_id = f"ses-existing-{uuid.uuid4()}"
        db = SessionLocal()
        try:
            db.add(AssistantSession(
                id=ses_id, user_id="u-free", mode="chat",
                messages="[]", tool_calls="[]",
            ))
            db.commit()
        finally:
            db.close()

        call_count = {"n": 0}

        def _fake_count_total(user_id: str) -> int:
            call_count["n"] += 1
            return 99  # definitely exhausted

        monkeypatch.setattr(chat_mod, "_count_total_sessions", _fake_count_total)

        # Stub orchestrator to avoid LLM calls
        def _fake_run_chat(user_id, history, *, session_id=None, mode="chat", model=None, tier="free", **kwargs):
            return {
                "reply": "ok",
                "session_id": session_id or "ses-new",
                "tool_calls_summary": [],
                "citations": [],
                "factor_scores": None,
            }

        from services.assistant import orchestrator as orch_mod
        monkeypatch.setattr(orch_mod, "run_chat", _fake_run_chat)

        result = chat_mod.send_message(
            user_id="u-free",
            user_message="hello",
            session_id=ses_id,  # existing session — must not be blocked
            tier="free",
        )
        db2 = SessionLocal()
        try:
            db2.query(AssistantSession).filter_by(id=ses_id).delete()
            db2.commit()
        finally:
            db2.close()
        # When session_id is supplied, trial gate is skipped regardless of tier
        assert result.get("tier_required") is not True, (
            "Existing session must not be blocked by trial-slot gate"
        )
        assert call_count["n"] == 0, (
            "_count_total_sessions should not be called when session_id is supplied"
        )

    def test_pro_tier_never_blocked_by_trial_gate(self, monkeypatch):
        """Pro and Pro+ tiers never hit the free-trial gate even with new sessions."""
        from services.assistant import chat as chat_mod


        def _fake_count_total(user_id: str) -> int:
            return 99  # would block a free user

        monkeypatch.setattr(chat_mod, "_count_total_sessions", _fake_count_total)

        def _fake_run_chat(user_id, history, *, session_id=None, mode="chat", model=None, tier="free", **kwargs):
            return {
                "reply": "ok",
                "session_id": "ses-new",
                "tool_calls_summary": [],
                "citations": [],
                "factor_scores": None,
            }

        from services.assistant import orchestrator as orch_mod
        monkeypatch.setattr(orch_mod, "run_chat", _fake_run_chat)

        for tier in ("pro", "pro+"):
            result = chat_mod.send_message(
                user_id="u-pro",
                user_message="hello",
                session_id=None,
                tier=tier,
            )
            assert result.get("tier_required") is not True, (
                f"tier={tier!r} must never be blocked by trial gate"
            )


# ---------------------------------------------------------------------------
# INV-TIER-MONTHLY-CAP: >=50 sessions routes to haiku model
# ---------------------------------------------------------------------------


class TestINVTIERMONTHLYCAP_HaikuDowngrade:
    """INV-TIER-MONTHLY-CAP: free-tier users with >=50 monthly sessions use haiku."""

    def test_haiku_model_id_constant(self):
        """_HAIKU_MODEL must be exactly 'claude-haiku-4-5-20251001' (load-bearing ID)."""
        from services.assistant.chat import _HAIKU_MODEL, _SESSION_MONTHLY_CAP
        assert _HAIKU_MODEL == "claude-haiku-4-5-20251001", (
            f"INV-TIER-MONTHLY-CAP: haiku model ID changed — expected "
            f"'claude-haiku-4-5-20251001', got {_HAIKU_MODEL!r}"
        )
        assert _SESSION_MONTHLY_CAP == 50, (
            f"INV-TIER-MONTHLY-CAP: SESSION_MONTHLY_CAP changed — expected 50, got {_SESSION_MONTHLY_CAP}"
        )

    def test_haiku_selected_when_monthly_cap_reached(self, monkeypatch):
        """When monthly sessions >= 50, the orchestrator receives model='claude-haiku-...'."""
        from services.assistant import chat as chat_mod

        monkeypatch.setattr(chat_mod, "_count_monthly_sessions", lambda uid: 50)
        monkeypatch.setattr(chat_mod, "_count_total_sessions", lambda uid: 0)

        captured = {}

        def _fake_run_chat(user_id, history, *, session_id=None, mode="chat", model=None, tier="free", **kwargs):
            captured["model"] = model
            return {
                "reply": "ok",
                "session_id": "ses-x",
                "tool_calls_summary": [],
                "citations": [],
                "factor_scores": None,
            }

        from services.assistant import orchestrator as orch_mod
        monkeypatch.setattr(orch_mod, "run_chat", _fake_run_chat)

        chat_mod.send_message(
            user_id="u-heavy",
            user_message="hi",
            session_id=None,
            tier="free",
        )
        assert captured.get("model") == "claude-haiku-4-5-20251001", (
            f"INV-TIER-MONTHLY-CAP: expected haiku model, got {captured.get('model')!r}"
        )

    def test_haiku_not_selected_below_cap(self, monkeypatch):
        """Under the 50-session cap, model is None (caller's default applies)."""
        from services.assistant import chat as chat_mod

        monkeypatch.setattr(chat_mod, "_count_monthly_sessions", lambda uid: 49)
        monkeypatch.setattr(chat_mod, "_count_total_sessions", lambda uid: 0)

        captured = {}

        def _fake_run_chat(user_id, history, *, session_id=None, mode="chat", model=None, tier="free", **kwargs):
            captured["model"] = model
            return {
                "reply": "ok",
                "session_id": "ses-y",
                "tool_calls_summary": [],
                "citations": [],
                "factor_scores": None,
            }

        from services.assistant import orchestrator as orch_mod
        monkeypatch.setattr(orch_mod, "run_chat", _fake_run_chat)

        chat_mod.send_message(
            user_id="u-light",
            user_message="hi",
            session_id=None,
            tier="free",
        )
        assert captured.get("model") is None, (
            f"INV-TIER-MONTHLY-CAP: expected model=None below cap, got {captured.get('model')!r}"
        )
