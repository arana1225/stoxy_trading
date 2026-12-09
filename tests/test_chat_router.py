"""
Chat Router Schema Validation Tests — P1.8.11

Validates that run_chat() returns the correct schema for every response_type,
and that send_message() surfaces those fields correctly to the API layer.

All imports inside the SUT are lazy (inside function bodies), so patches must
target the original module where each symbol is defined, not the caller module.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

pytestmark = [pytest.mark.llm_safety, pytest.mark.integration]


# ---------------------------------------------------------------------------
# Schema contracts
# ---------------------------------------------------------------------------

_RUN_CHAT_REQUIRED_KEYS = {
    "reply",
    "session_id",
    "tool_calls_summary",
    "tool_data",
    "citations",
    "factor_scores",
    "reflection_prompts",
    "response_type",
    "coverage_level",
}

_SEND_MESSAGE_REQUIRED_KEYS = {
    "reply",
    "session_id",
    "tool_calls_summary",
    "tier_required",
    "required_tier",
    "citations",
    "factor_scores",
    "reflection_prompts",
    "response_type",
    "coverage_level",
}

_VALID_RESPONSE_TYPES = {"answer", "refusal", "fallback", "partial", "reauth_required", "clarification"}


# ---------------------------------------------------------------------------
# run_chat schema tests
# ---------------------------------------------------------------------------

class TestRunChatSchema:
    """
    run_chat uses lazy imports inside the function body, so each dependency is
    patched at its canonical module path (where it is *defined*), not on
    the orchestrator module (where it is *imported*).
    """

    def _run(self, reply: str = "Test reply."):
        from services.assistant import orchestrator

        with (
            patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "general")),
            patch.object(orchestrator, "_persist_session", return_value=None),
            patch.object(orchestrator, "_write_audit_log", return_value=None),
            patch.object(orchestrator, "_check_feature_flag", return_value=False),
            patch("services.llm.claude_provider.complete_with_tools", return_value=reply),
            patch("services.llm.output_guard.guard", return_value=reply),
            patch("services.llm.tool_catalog.TOOL_DEFINITIONS", []),
            patch("services.llm.tool_catalog.dispatch_tool", return_value={}),
        ):
            from services.assistant.orchestrator import run_chat
            return run_chat(
                "test_user",
                [{"role": "user", "content": "What is RELIANCE's PE?"}],
            )

    def test_all_required_keys_present(self):
        result = self._run()
        missing = _RUN_CHAT_REQUIRED_KEYS - set(result.keys())
        assert not missing, f"Missing keys: {missing}"

    def test_response_type_is_valid(self):
        result = self._run()
        assert result["response_type"] in _VALID_RESPONSE_TYPES

    def test_citations_is_list(self):
        result = self._run()
        assert isinstance(result["citations"], list)

    def test_reflection_prompts_is_list(self):
        result = self._run()
        assert isinstance(result["reflection_prompts"], list)

    def test_tool_calls_summary_is_list(self):
        result = self._run()
        assert isinstance(result["tool_calls_summary"], list)

    def test_tool_data_is_dict(self):
        result = self._run()
        assert isinstance(result["tool_data"], dict)

    def test_session_id_is_string(self):
        result = self._run()
        assert isinstance(result["session_id"], str) and len(result["session_id"]) > 0

    def test_reply_is_string(self):
        result = self._run("Hello from Stoxy.")
        assert result["reply"] == "Hello from Stoxy."

    def test_normal_answer_response_type(self):
        result = self._run("Here are details about RELIANCE.")
        assert result["response_type"] == "answer"

    def test_fallback_response_type(self):
        # response_type=="fallback" is set when complete_with_tools returns None
        # AND no tool data was collected (total failure). Text-matching is gone.
        from services.assistant import orchestrator

        with (
            patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "general")),
            patch.object(orchestrator, "_persist_session", return_value=None),
            patch.object(orchestrator, "_write_audit_log", return_value=None),
            patch.object(orchestrator, "_check_feature_flag", return_value=False),
            patch("services.llm.claude_provider.complete_with_tools", return_value=None),
            patch("services.llm.output_guard.guard", side_effect=lambda r, *a, **kw: r),
            patch("services.llm.tool_catalog.TOOL_DEFINITIONS", []),
            patch("services.llm.tool_catalog.dispatch_tool", return_value={}),
        ):
            from services.assistant.orchestrator import run_chat
            result = run_chat("test_user", [{"role": "user", "content": "What is RELIANCE?"}])
        assert result["response_type"] == "fallback"

    def test_partial_response_type_when_tools_ran(self):
        # When complete_with_tools returns None but tool_data has results,
        # response_type must be "partial" and reply contains the tool data.
        from services.assistant import orchestrator

        _FAKE_TOOL_DATA = {
            "get_symbol_digest:{}": {
                "symbol": "RELIANCE",
                "last_price": 2850.0,
                "change_pct": 1.2,
                "rsi": 62.0,
                "regime": "TRENDING",
            }
        }

        def _fake_handler(tool_name: str, tool_input: dict, **_kw) -> dict:
            return _FAKE_TOOL_DATA.get(f"{tool_name}:{{}}", {})

        def _fake_complete(**kwargs):
            # Simulate tools running via the handler, then LLM failing
            h = kwargs.get("tool_handler")
            if h:
                h("get_symbol_digest", {})
            return None

        with (
            patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "general")),
            patch.object(orchestrator, "_persist_session", return_value=None),
            patch.object(orchestrator, "_write_audit_log", return_value=None),
            patch.object(orchestrator, "_check_feature_flag", return_value=False),
            patch("services.llm.claude_provider.complete_with_tools", side_effect=_fake_complete),
            patch("services.llm.output_guard.guard", side_effect=lambda r, *a, **kw: r),
            patch("services.llm.tool_catalog.TOOL_DEFINITIONS", []),
            patch("services.llm.tool_catalog.dispatch_tool", side_effect=_fake_handler),
        ):
            from services.assistant.orchestrator import run_chat
            result = run_chat("test_user", [{"role": "user", "content": "Tell me about RELIANCE"}])
        assert result["response_type"] == "partial"
        assert "RELIANCE" in result["reply"] or "2,850" in result["reply"]

    def test_no_snapshot_on_fallback(self):
        # When LLM returns None, stock_snapshot must be None regardless of symbol.
        from services.assistant import orchestrator

        with (
            patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "general")),
            patch.object(orchestrator, "_persist_session", return_value=None),
            patch.object(orchestrator, "_write_audit_log", return_value=None),
            patch.object(orchestrator, "_check_feature_flag", return_value=False),
            patch("services.llm.claude_provider.complete_with_tools", return_value=None),
            patch("services.llm.output_guard.guard", side_effect=lambda r, *a, **kw: r),
            patch("services.llm.tool_catalog.TOOL_DEFINITIONS", []),
            patch("services.llm.tool_catalog.dispatch_tool", return_value={}),
            patch.object(orchestrator, "_stock_snapshot_payload",
                         return_value={"symbol": "RELIANCE", "tailwinds": []}),
        ):
            from services.assistant.orchestrator import run_chat
            result = run_chat(
                "test_user",
                [{"role": "user", "content": "What are RELIANCE's tailwinds?"}],
            )
        assert result.get("stock_snapshot") is None

    def test_factor_scores_none_when_flag_off(self):
        result = self._run()
        assert result["factor_scores"] is None

    def test_citations_extracted_from_reply(self):
        reply = "RELIANCE Q4 [src:mc_2026-05-15_a1] was solid. [src:nse_fil_b2]"
        result = self._run(reply=reply)
        assert "mc_2026-05-15_a1" in result["citations"]
        assert "nse_fil_b2" in result["citations"]

    def test_no_duplicate_citations(self):
        reply = "[src:abc] [src:abc] [src:def]"
        result = self._run(reply=reply)
        assert result["citations"].count("abc") == 1

    def test_audit_log_written_on_normal_turn(self):
        """_write_audit_log must be called exactly once per normal turn."""
        from services.assistant import orchestrator

        mock_audit = MagicMock()
        with (
            patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "general")),
            patch.object(orchestrator, "_persist_session", return_value=None),
            patch.object(orchestrator, "_write_audit_log", mock_audit),
            patch.object(orchestrator, "_check_feature_flag", return_value=False),
            patch("services.llm.claude_provider.complete_with_tools", return_value="Reply."),
            patch("services.llm.output_guard.guard", return_value="Reply."),
            patch("services.llm.tool_catalog.TOOL_DEFINITIONS", []),
            patch("services.llm.tool_catalog.dispatch_tool", return_value={}),
        ):
            from services.assistant.orchestrator import run_chat
            run_chat("test_user", [{"role": "user", "content": "hi"}])

        mock_audit.assert_called_once()


# ---------------------------------------------------------------------------
# reauth_required path
# ---------------------------------------------------------------------------

class TestReauthRequired:
    def test_reauth_response_schema(self):
        """When any tool returns auth_expired, run_chat must short-circuit and
        return reauth_required without passing the LLM reply to the caller."""
        from services.assistant import orchestrator

        def _fake_complete_with_tools(**kwargs):
            # Simulate the tool loop calling the handler before returning
            handler = kwargs.get("tool_handler")
            if handler:
                handler("get_holdings", {})
            return "hallucinated portfolio value is ₹9,99,999"

        with (
            patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "portfolio_query")),
            patch.object(orchestrator, "_persist_session", return_value=None),
            patch.object(orchestrator, "_write_audit_log", return_value=None),
            patch.object(orchestrator, "_check_feature_flag", return_value=False),
            patch("services.llm.claude_provider.complete_with_tools", side_effect=_fake_complete_with_tools),
            patch("services.llm.output_guard.guard", return_value="should not be used"),
            patch("services.llm.tool_catalog.TOOL_DEFINITIONS", []),
            patch("services.llm.tool_catalog.dispatch_tool",
                  return_value={"status": "auth_expired", "expires_at": "2026-05-23T06:00:00Z"}),
        ):
            from services.assistant.orchestrator import run_chat
            result = run_chat("test_user", [{"role": "user", "content": "What is my portfolio?"}])

        assert result["response_type"] == "reauth_required"
        assert result["factor_scores"] is None
        assert result["citations"] == []
        assert result["reflection_prompts"] == []
        # Hallucinated reply must NOT appear
        assert "9,99,999" not in result["reply"]
        # All required keys must be present
        assert not (_RUN_CHAT_REQUIRED_KEYS - set(result.keys()))

    def test_audit_log_written_on_reauth(self):
        """_write_audit_log must still be called even on the reauth short-circuit."""
        from services.assistant import orchestrator

        def _fake_complete(**kwargs):
            handler = kwargs.get("tool_handler")
            if handler:
                handler("get_holdings", {})
            return "hallucinated"

        mock_audit = MagicMock()
        with (
            patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "portfolio_query")),
            patch.object(orchestrator, "_persist_session", return_value=None),
            patch.object(orchestrator, "_write_audit_log", mock_audit),
            patch.object(orchestrator, "_check_feature_flag", return_value=False),
            patch("services.llm.claude_provider.complete_with_tools", side_effect=_fake_complete),
            patch("services.llm.output_guard.guard", return_value="unused"),
            patch("services.llm.tool_catalog.TOOL_DEFINITIONS", []),
            patch("services.llm.tool_catalog.dispatch_tool",
                  return_value={"status": "auth_expired"}),
        ):
            from services.assistant.orchestrator import run_chat
            run_chat("test_user", [{"role": "user", "content": "portfolio?"}])

        mock_audit.assert_called_once()
        # guard_actions should record the short-circuit reason
        call_kwargs = mock_audit.call_args
        guard_actions = call_kwargs.kwargs.get("guard_actions") or call_kwargs.args[7]
        assert any("auth_expired" in str(a) for a in guard_actions)


# ---------------------------------------------------------------------------
# send_message schema tests
# ---------------------------------------------------------------------------

class TestSendMessageSchema:
    """
    send_message imports run_chat lazily (inside the function body), so the patch
    target is 'services.assistant.orchestrator.run_chat', not 'services.assistant.chat.run_chat'.
    """

    _MOCK_RESULT = {
        "reply": "RELIANCE P/E is 24.",
        "session_id": "sess_abc123",
        "tool_calls_summary": [],
        "tool_data": {},
        "citations": ["mc_chunk_1"],
        "factor_scores": None,
        "reflection_prompts": [],
        "response_type": "answer",
        "coverage_level": None,
    }

    def _send(self, tier: str = "pro", session_id: str | None = None):
        from services.assistant import chat as chat_module

        with (
            patch("services.assistant.orchestrator.run_chat", return_value=self._MOCK_RESULT),
            patch.object(chat_module, "_count_monthly_sessions", return_value=0),
        ):
            from services.assistant.chat import send_message
            return send_message("test_user", "What is RELIANCE PE?", tier=tier, session_id=session_id)

    def test_all_required_keys_present(self):
        result = self._send()
        missing = _SEND_MESSAGE_REQUIRED_KEYS - set(result.keys())
        assert not missing, f"Missing keys from send_message: {missing}"

    def test_tier_required_false_for_normal_turn(self):
        result = self._send(tier="pro")
        assert result["tier_required"] is False
        assert result["required_tier"] is None

    def test_tier_gate_for_free_exceeded(self):
        from services.assistant import chat as chat_module

        with patch.object(chat_module, "_count_total_sessions", return_value=5):
            from services.assistant.chat import send_message
            result = send_message("test_user", "hi", tier="free", session_id=None)

        assert result["tier_required"] is True
        assert result["required_tier"] == "pro"

    def test_citations_passed_through(self):
        result = self._send()
        assert result["citations"] == ["mc_chunk_1"]

    def test_response_type_passed_through(self):
        result = self._send()
        assert result["response_type"] == "answer"

    def test_continuing_session_not_gated(self):
        """Continuing an existing session must never hit the trial gate."""
        from services.assistant import chat as chat_module

        with (
            patch.object(chat_module, "_count_total_sessions", return_value=99),
            patch("services.assistant.orchestrator.run_chat", return_value=self._MOCK_RESULT),
            patch.object(chat_module, "_count_monthly_sessions", return_value=0),
            patch.object(chat_module, "_load_history", return_value=[]),
        ):
            from services.assistant.chat import send_message
            result = send_message("test_user", "hi", tier="free", session_id="existing_sess")

        assert result["tier_required"] is False

    def test_reflection_prompts_is_list(self):
        result = self._send()
        assert isinstance(result["reflection_prompts"], list)

    def test_factor_scores_passed_through(self):
        result = self._send()
        assert result["factor_scores"] is None  # mock returns None
