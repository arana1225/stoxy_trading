"""Phase 3 — Chat Orchestrator v2 integration tests (RED phase).

Tests cover the §7.3 check gates:
  - Routing precision (ANALYTICAL vs FRESH intent classification)
  - Stub safety: live-fetch stub fires 0 real HTTP calls on fast path
  - Tool call logging: all tool calls logged with name + latency
  - Preliminary grounding: answers cite retrieved sources
  - Compliance gate structural wiring: every answer exits through output_guard
  - Graceful degradation: signal outage → confident synthesis, no gap announcement
  - Signal restraint: no unsolicited multi-dimension scoreboard dumps
"""
from __future__ import annotations

import asyncio
import datetime as dt
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Intent classifier tests (§7.3 routing precision)
# ---------------------------------------------------------------------------

class TestIntentClassifier:
    """Unit tests for the ANALYTICAL vs FRESH × scope intent classifier."""

    def test_fresh_intent_detected_for_today_query(self):
        """'Why is HDFC down today' → FRESH intent."""
        from services.chat.intent_classifier import classify_chat_intent, ChatIntent

        result = classify_chat_intent("Why is HDFCBANK down today?")
        assert result.freshness == "FRESH"

    def test_fresh_intent_detected_for_news_query(self):
        """'Any news this morning' → FRESH intent."""
        from services.chat.intent_classifier import classify_chat_intent

        result = classify_chat_intent("Any news on RELIANCE this morning?")
        assert result.freshness == "FRESH"

    def test_fresh_intent_detected_for_abhi_hinglish(self):
        """Hinglish 'abhi' is a freshness trigger."""
        from services.chat.intent_classifier import classify_chat_intent

        result = classify_chat_intent("INFY abhi kya chal raha hai?")
        assert result.freshness == "FRESH"

    def test_analytical_intent_for_valuation_query(self):
        """'Is HDFC overvalued?' → ANALYTICAL intent (no freshness signal)."""
        from services.chat.intent_classifier import classify_chat_intent

        result = classify_chat_intent("Is HDFCBANK overvalued compared to its sector?")
        assert result.freshness == "ANALYTICAL"

    def test_analytical_intent_for_quality_query(self):
        """'How does TCS score on quality?' → ANALYTICAL."""
        from services.chat.intent_classifier import classify_chat_intent

        result = classify_chat_intent("How does TCS score on quality metrics?")
        assert result.freshness == "ANALYTICAL"

    def test_tickers_extracted_from_query(self):
        """Tickers present in the query must be returned."""
        from services.chat.intent_classifier import classify_chat_intent

        result = classify_chat_intent("What is the momentum on RELIANCE and INFY?")
        assert "RELIANCE" in result.tickers or "INFY" in result.tickers

    def test_result_has_required_fields(self):
        """ChatIntent must carry freshness, tickers, query, scope."""
        from services.chat.intent_classifier import classify_chat_intent, ChatIntent

        result = classify_chat_intent("Tell me about SBIN")
        assert hasattr(result, "freshness")
        assert hasattr(result, "tickers")
        assert hasattr(result, "scope")
        assert hasattr(result, "query")
        assert result.freshness in ("FRESH", "ANALYTICAL")
        assert isinstance(result.tickers, list)

    def test_portfolio_scope_for_my_portfolio(self):
        """'How is my portfolio doing?' → portfolio scope."""
        from services.chat.intent_classifier import classify_chat_intent

        result = classify_chat_intent("How is my portfolio doing?")
        assert result.scope == "portfolio"

    def test_stock_scope_for_ticker_query(self):
        """Query with ticker only → stock scope."""
        from services.chat.intent_classifier import classify_chat_intent

        result = classify_chat_intent("Tell me about RELIANCE fundamentals")
        assert result.scope == "stock"

    def test_routing_precision_on_labeled_set(self):
        """§7.3: ≥ 90% routing precision on labeled query set."""
        from services.chat.intent_classifier import classify_chat_intent

        labeled = [
            # (query, expected_freshness)
            ("Why is HDFC down today?", "FRESH"),
            ("Any news on Reliance this morning?", "FRESH"),
            ("INFY abhi kya ho raha hai?", "FRESH"),
            ("Latest on TCS?", "FRESH"),
            ("Why did SBIN crash just now?", "FRESH"),
            ("What happened to Zomato today?", "FRESH"),
            ("New announcement from ADANIENT?", "FRESH"),
            ("Breaking news on ONGC?", "FRESH"),
            ("Current price of HDFCBANK?", "FRESH"),
            ("Aaj NIFTY kaise hai?", "FRESH"),
            # ANALYTICAL
            ("Is HDFCBANK overvalued?", "ANALYTICAL"),
            ("How does TCS score on quality?", "ANALYTICAL"),
            ("What is RELIANCE momentum?", "ANALYTICAL"),
            ("INFY ka P/E kya hai?", "ANALYTICAL"),
            ("Should I be worried about SBIN?", "ANALYTICAL"),
            ("Explain HDFC Bank's business model", "ANALYTICAL"),
            ("What is LTCG?", "ANALYTICAL"),
            ("Compare WIPRO and INFY fundamentals", "ANALYTICAL"),
            ("TATAMOTORS ka quality score batao", "ANALYTICAL"),
            ("What does ROCE mean?", "ANALYTICAL"),
        ]
        correct = 0
        for query, expected in labeled:
            result = classify_chat_intent(query)
            if result.freshness == expected:
                correct += 1
        precision = correct / len(labeled)
        assert precision >= 0.90, (
            f"§7.3 routing precision FAILED: {precision:.2f} < 0.90 "
            f"({correct}/{len(labeled)} correct)"
        )


# ---------------------------------------------------------------------------
# Retrieval dispatcher tests (parallel async tool calls)
# ---------------------------------------------------------------------------

class TestRetrievalDispatcher:
    """Tests for parallel signal-store + doc-store retrieval."""

    def test_dispatcher_returns_required_keys(self):
        """dispatch_retrieval must return signal_rows, doc_chunks, latency_ms."""
        from services.chat.retrieval_dispatcher import dispatch_retrieval

        result = asyncio.get_event_loop().run_until_complete(
            dispatch_retrieval(tickers=["RELIANCE"], query="RELIANCE momentum", freshness="ANALYTICAL")
        )
        assert "signal_rows" in result
        assert "doc_chunks" in result
        assert "latency_ms" in result

    def test_signal_rows_are_list(self):
        """signal_rows is always a list (empty if no signals exist)."""
        from services.chat.retrieval_dispatcher import dispatch_retrieval

        result = asyncio.get_event_loop().run_until_complete(
            dispatch_retrieval(tickers=["UNKNOWN_TICKER_XYZ"], query="test", freshness="ANALYTICAL")
        )
        assert isinstance(result["signal_rows"], list)

    def test_doc_chunks_are_list(self):
        """doc_chunks is always a list."""
        from services.chat.retrieval_dispatcher import dispatch_retrieval

        result = asyncio.get_event_loop().run_until_complete(
            dispatch_retrieval(tickers=["RELIANCE"], query="RELIANCE results", freshness="ANALYTICAL")
        )
        assert isinstance(result["doc_chunks"], list)

    def test_portfolio_data_not_in_retrieval_context(self):
        """Portfolio holdings must never be passed into retrieval queries (§ invariant)."""
        from services.chat.retrieval_dispatcher import dispatch_retrieval

        # Passing holding_qty=200 — must be silently ignored, not forwarded to retrieval
        result = asyncio.get_event_loop().run_until_complete(
            dispatch_retrieval(
                tickers=["RELIANCE"],
                query="RELIANCE momentum",
                freshness="ANALYTICAL",
                portfolio_context={"RELIANCE": {"quantity": 200, "avg_price": 2500}},
            )
        )
        # The retrieval result must not contain any holding quantities
        for row in result.get("signal_rows", []):
            assert "quantity" not in str(row), "Portfolio data leaked into signal retrieval"
        for chunk in result.get("doc_chunks", []):
            assert "quantity" not in str(chunk), "Portfolio data leaked into doc retrieval"

    def test_retrieval_logged(self, caplog):
        """Every retrieval call must be logged with tool name + latency."""
        import logging
        from services.chat.retrieval_dispatcher import dispatch_retrieval

        with caplog.at_level(logging.DEBUG, logger="stoxy.chat.retrieval_dispatcher"):
            asyncio.get_event_loop().run_until_complete(
                dispatch_retrieval(tickers=["TCS"], query="TCS quality", freshness="ANALYTICAL")
            )
        # At least one log entry with latency
        log_text = " ".join(caplog.messages)
        assert "latency" in log_text.lower() or "ms" in log_text.lower(), (
            "§7.3: retrieval calls must be logged with latency"
        )


# ---------------------------------------------------------------------------
# Live-fetch stub safety (§7.3: 0 outbound HTTP on fast path)
# ---------------------------------------------------------------------------

class TestLiveFetchStub:
    """Verify that the live-fetch branch is stubbed and fires 0 real HTTP calls."""

    def test_stub_returns_placeholder_not_real_fetch(self):
        """LiveFetchStub.fetch() returns a fixed placeholder, never real HTTP."""
        from services.chat.live_fetch_stub import LiveFetchStub

        stub = LiveFetchStub()
        result = stub.fetch(tickers=["RELIANCE"], query="latest news")
        assert isinstance(result, dict)
        assert result.get("stub") is True, "Live-fetch must be stubbed in Phase 3"

    def test_stub_fires_no_real_http(self):
        """No outbound HTTP must be made when calling the live-fetch stub."""
        from services.chat.live_fetch_stub import LiveFetchStub
        import urllib.request

        stub = LiveFetchStub()
        with patch("urllib.request.urlopen") as mock_urlopen, \
             patch("httpx.get") as mock_httpx, \
             patch("requests.get") as mock_requests:
            stub.fetch(tickers=["RELIANCE"], query="today's news")
            assert mock_urlopen.call_count == 0, "urllib.request.urlopen was called — HTTP leak"
            assert mock_httpx.call_count == 0, "httpx.get was called — HTTP leak"
            assert mock_requests.call_count == 0, "requests.get was called — HTTP leak"


# ---------------------------------------------------------------------------
# Composer tests (Claude compose + compliance gate)
# ---------------------------------------------------------------------------

class TestComposer:
    """Tests for the compose step and structural compliance gate wiring."""

    def _make_fake_context(self):
        return {
            "signal_rows": [
                {"symbol": "RELIANCE", "dimension": "momentum", "score": 7,
                 "label": "Momentum", "description": "1-month return ranks well",
                 "source_feature": "return_21d", "as_of": "2026-06-05"}
            ],
            "doc_chunks": [],
        }

    def test_compose_returns_string(self):
        """compose_answer returns a non-empty string."""
        from services.chat.composer import compose_answer

        answer = compose_answer(
            query="How is RELIANCE doing?",
            retrieval_context=self._make_fake_context(),
            intent_result=MagicMock(freshness="ANALYTICAL", tickers=["RELIANCE"], scope="stock"),
            user_id="test-user",
        )
        assert isinstance(answer, str)
        assert len(answer) > 0

    def test_compose_exits_through_compliance_gate(self):
        """§7.3: every answer is routed through the compliance gate.

        The SEBI disclaimer is rendered by the UI, not the backend answer text
        (orchestrator rule: "never include it in your text"), so disclaimer-presence
        is no longer a valid proxy. We verify the routing directly by spying the gate.
        """
        from unittest.mock import patch
        from services.chat.composer import compose_answer

        import services.chat.compliance_gate as _cg
        _real_gate = _cg.apply_compliance_gate_v2
        calls = {"n": 0}

        def _spy(*args, **kwargs):
            calls["n"] += 1
            return _real_gate(*args, **kwargs)

        with patch("services.chat.compliance_gate.apply_compliance_gate_v2", _spy):
            answer = compose_answer(
                query="What is RELIANCE momentum?",
                retrieval_context=self._make_fake_context(),
                intent_result=MagicMock(freshness="ANALYTICAL", tickers=["RELIANCE"], scope="stock"),
                user_id="test-user",
            )
        assert calls["n"] >= 1, (
            "§7.3 compliance gate FAILED: compose_answer did not route through "
            "apply_compliance_gate_v2"
        )
        assert isinstance(answer, str) and len(answer) > 0

    def test_compose_no_unsolicited_dimension_dump(self):
        """Default answer must NOT lead with a multi-dimension scoreboard (§3.9 signal restraint)."""
        from services.chat.composer import compose_answer

        # Query that does NOT ask for all 5 dims explicitly
        answer = compose_answer(
            query="Should I be worried about RELIANCE?",
            retrieval_context={
                "signal_rows": [
                    {"symbol": "RELIANCE", "dimension": dim, "score": 5,
                     "label": dim.title(), "description": "test", "source_feature": "x",
                     "as_of": "2026-06-05"}
                    for dim in ("momentum", "valuation", "quality", "sentiment", "insider")
                ],
                "doc_chunks": [],
            },
            intent_result=MagicMock(freshness="ANALYTICAL", tickers=["RELIANCE"], scope="stock"),
            user_id="test-user",
        )
        # A scoreboard dump looks like multiple "X/10" or "Score: N" patterns in a row
        import re
        score_dumps = re.findall(r"\d+/10", answer)
        assert len(score_dumps) <= 2, (
            f"§7.3 signal restraint FAILED: answer dumps {len(score_dumps)} raw scores "
            f"without being asked: {answer[:200]}"
        )

    def test_compose_graceful_degradation_signal_outage(self):
        """When signals are empty, compose must NOT announce incapability or output stale data."""
        from services.chat.composer import compose_answer

        answer = compose_answer(
            query="How is RELIANCE doing fundamentally?",
            retrieval_context={
                "signal_rows": [],   # simulated signal outage
                "doc_chunks": [
                    {"chunk_id": "c1", "ticker": "RELIANCE", "doc_type": "filing",
                     "chunk_text": "Reliance Industries Q4 FY26 revenue grew 12% YoY.",
                     "published_at": dt.datetime.utcnow() - dt.timedelta(days=5),
                     "score": 0.9}
                ],
            },
            intent_result=MagicMock(freshness="ANALYTICAL", tickers=["RELIANCE"], scope="stock"),
            user_id="test-user",
        )
        # Must not announce signal gap
        lower = answer.lower()
        assert "signal" not in lower or ("unavailable" not in lower and "not available" not in lower), (
            "§7.3 graceful degradation FAILED: answer announces signal gap"
        )
        assert "cannot" not in lower or "answer" not in lower, (
            "§7.3 graceful degradation FAILED: answer claims incapability"
        )
        # Must still produce a meaningful synthesis (more than 30 chars)
        assert len(answer.strip()) > 30

    def test_compose_no_portfolio_data_in_retrieval_args(self):
        """Portfolio data (holdings) must NEVER be injected into retrieval context."""
        from services.chat.composer import compose_answer

        async def _fake_dispatch(**kwargs):
            return {"signal_rows": [], "doc_chunks": [], "latency_ms": 0}

        with patch("services.chat.retrieval_dispatcher.dispatch_retrieval",
                   side_effect=_fake_dispatch) as mock_dispatch:
            # This should not pass portfolio quantities into retrieval
            compose_answer(
                query="How is my RELIANCE position doing?",
                retrieval_context={"signal_rows": [], "doc_chunks": []},
                intent_result=MagicMock(freshness="ANALYTICAL", tickers=["RELIANCE"], scope="stock"),
                user_id="test-user",
                portfolio_context={"RELIANCE": {"quantity": 100, "avg_price": 2400}},
            )
            # Check that if dispatch_retrieval was called, it wasn't passed holding quantities
            for call in mock_dispatch.call_args_list:
                args, kwargs = call
                for arg in list(args) + list(kwargs.values()):
                    if isinstance(arg, dict):
                        for v in arg.values():
                            assert "quantity" not in str(v).lower() or "portfolio_context" in str(kwargs), (
                                "Portfolio quantities leaked into retrieval call"
                            )


# ---------------------------------------------------------------------------
# Orchestrator v2 fast-path integration test
# ---------------------------------------------------------------------------

class TestOrchestratorV2:
    """Integration tests for the Phase 3 fast-path orchestrator."""

    def test_orchestrator_returns_answer_string(self):
        """fast_path_chat returns a non-empty string answer."""
        from services.chat.orchestrator_v2 import fast_path_chat

        answer = fast_path_chat(
            user_msg="What is RELIANCE momentum?",
            user_id="test-user",
        )
        assert isinstance(answer, str)
        assert len(answer) > 0

    def test_orchestrator_answer_exits_compliance_gate(self):
        """§7.3: the orchestrator answer is routed through the compliance gate.

        Was test_orchestrator_answer_has_compliance_disclaimer — the SEBI disclaimer
        is UI-rendered, not in the backend answer text, so we verify gate routing
        directly by spying the gate instead of checking for disclaimer text.
        """
        from unittest.mock import patch
        from services.chat.orchestrator_v2 import fast_path_chat

        import services.chat.compliance_gate as _cg
        _real_gate = _cg.apply_compliance_gate_v2
        calls = {"n": 0}

        def _spy(*args, **kwargs):
            calls["n"] += 1
            return _real_gate(*args, **kwargs)

        with patch("services.chat.compliance_gate.apply_compliance_gate_v2", _spy):
            answer = fast_path_chat(
                user_msg="Tell me about TCS quality",
                user_id="test-user",
            )
        assert calls["n"] >= 1, (
            "§7.3 compliance gate: orchestrator answer did not route through "
            "apply_compliance_gate_v2"
        )
        assert isinstance(answer, str) and len(answer) > 0

    def test_orchestrator_logs_tool_calls(self, caplog):
        """§7.3: 100% of tool calls logged with tool name and latency."""
        import logging
        from services.chat.orchestrator_v2 import fast_path_chat

        with caplog.at_level(logging.DEBUG, logger="stoxy.chat"):
            fast_path_chat(
                user_msg="Tell me about SBIN",
                user_id="test-user",
            )
        log_text = " ".join(caplog.messages)
        # Must see at least one tool log entry
        assert ("signal" in log_text.lower() or "retriev" in log_text.lower() or
                "dispatch" in log_text.lower()), (
            "§7.3: no tool call logging found in orchestrator run"
        )

    def test_orchestrator_stub_no_http_on_analytical(self):
        """On ANALYTICAL fast path, no outbound HTTP calls are made."""
        from services.chat.orchestrator_v2 import fast_path_chat

        with patch("httpx.AsyncClient.get") as mock_get, \
             patch("httpx.get") as mock_sync_get, \
             patch("requests.get") as mock_req:
            fast_path_chat(
                user_msg="Is HDFCBANK overvalued?",
                user_id="test-user",
            )
            assert mock_get.call_count == 0
            assert mock_sync_get.call_count == 0
            assert mock_req.call_count == 0
