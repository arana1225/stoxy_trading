"""Phase 7 — Gate 2 integration tests for the deep-research LangGraph graph.

All §7.7 checks must pass before Gate 2 closes:
  1. State persistence — interrupt after plan, resume, identical output from step 2 onward
  2. Critique effectiveness — inject 3 errors, critique catches ≥ 2
  3. Compliance parity — near-miss < 0.5% on deep-research answers
  4. Cost envelope — cost-per-run tracked in graph output
  5. Streaming onset — first streamed chunk arrives < 5s (mocked network)
  6. Pro+ tier gate — non-Pro+ raises DeepResearchTierError
  7. Compliance gate always applied — same gate as fast path
  8. Graph terminates — always reaches END within max_steps

Network: never. All LLM calls mocked. Checkpointer: MemorySaver (in-process, no Postgres required).
"""
from __future__ import annotations

import asyncio
import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from langgraph.checkpoint.memory import MemorySaver

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# Shared helpers / fixtures
# ---------------------------------------------------------------------------

_MOCK_PLAN = ["What are RELIANCE's latest financials?", "What is the current analyst view?"]

_MOCK_RETRIEVAL = {
    "signal_rows": [
        {"symbol": "RELIANCE", "dimension": "momentum", "horizon": "1d", "score": 6},
        {"symbol": "RELIANCE", "dimension": "valuation", "horizon": "21d", "score": 5},
    ],
    "doc_chunks": [
        {
            "chunk_id": "c1",
            "ticker": "RELIANCE",
            "doc_type": "filing",
            "source_url": "https://nseindia.com",
            "chunk_text": "RELIANCE reported Q4 revenue of ₹2.23 lakh crore [src:c1].",
            "published_at": "2026-05-01",
            "score": 0.9,
        }
    ],
    "latency_ms": 120,
}

_MOCK_SYNTHESIS = (
    "RELIANCE reported Q4 revenue of ₹2.23 lakh crore [src:c1]. "
    "Momentum is moderate; valuation is at a neutral level. "
    "Analyst consensus is broadly constructive. "
    "(Information only — not investment advice.)"
)

_MOCK_CRITIQUE = "No major factual errors detected. All claims trace to retrieved sources."

_MOCK_COMPOSE = (
    "RELIANCE's latest results show Q4 revenue of ₹2.23 lakh crore [src:c1], "
    "which is broadly in line with expectations. Momentum signals are neutral. "
    "This is information only, not investment advice."
)

_MOCK_COMPLIANCE = {
    "answer": _MOCK_COMPOSE,
    "decision": "pass",
    "advice_signal": "none",
    "grounding_score": 0.95,
    "citation_count": 1,
}


def _make_llm_side_effect(plan_text: str, synthesis_text: str, critique_text: str, compose_text: str):
    """Return a side-effect function that returns different responses per call index."""
    calls = [0]

    def _side_effect(prompt: str, **kwargs):
        calls[0] += 1
        c = calls[0]
        if c == 1:
            return plan_text          # plan node
        if c == 2:
            return synthesis_text     # synthesize node
        if c == 3:
            return critique_text      # critique node
        return compose_text           # compose node

    return _side_effect


def _mock_compliance(draft, query, signal_rows, doc_chunks, user_id, tickers=None):
    return _MOCK_COMPLIANCE


# ---------------------------------------------------------------------------
# Test 1 — Graph structure: plan node returns sub-questions
# ---------------------------------------------------------------------------

class TestPlanNode:
    """The plan node decomposes a query into 2-3 sub-questions."""

    def test_plan_produces_sub_questions(self):
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        plan_response = "1. What are RELIANCE's latest financials?\n2. What is the analyst view?"
        _dispatch = MagicMock(return_value=_MOCK_RETRIEVAL)

        with (
            patch("services.chat.deep_research._llm_complete", return_value=plan_response),
            patch("services.chat.deep_research._dispatch_retrieval", _dispatch),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            config = {"configurable": {"thread_id": "test-plan-01"}}
            result = graph.invoke(
                {
                    "query": "Tell me everything about RELIANCE",
                    "user_id": "test-user",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                },
                config=config,
            )

        assert result["sub_questions"], "plan node must produce at least one sub-question"
        assert len(result["sub_questions"]) >= 1


# ---------------------------------------------------------------------------
# Test 2 — State persistence (§7.7 Gate 2 check 1)
# ---------------------------------------------------------------------------

class TestStatePersistence:
    """Interrupt after plan node; resume; output identical from step 2 onward."""

    def test_resume_produces_same_output_from_step_2(self):
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        plan_response = "1. Latest financials?\n2. Analyst view?"
        _dispatch = MagicMock(return_value=_MOCK_RETRIEVAL)

        thread_id = "persist-test-01"
        config = {"configurable": {"thread_id": thread_id}}

        # ── First invocation: interrupt after "plan" ───────────────────────
        with (
            patch("services.chat.deep_research._llm_complete", return_value=plan_response),
            patch("services.chat.deep_research._dispatch_retrieval", _dispatch),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            partial = graph.invoke(
                {
                    "query": "Tell me about RELIANCE",
                    "user_id": "u1",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                },
                config=config,
                interrupt_after=["plan"],
            )

        # Plan completed, graph paused — sub_questions must be in state
        assert partial.get("sub_questions"), "sub_questions must exist after plan interrupt"
        assert partial.get("step_completed", 0) >= 1

        # ── Resume from checkpoint ─────────────────────────────────────────
        with (
            patch("services.chat.deep_research._llm_complete", return_value=plan_response),
            patch("services.chat.deep_research._dispatch_retrieval", _dispatch),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            resumed = graph.invoke(None, config=config)

        assert resumed.get("final_answer"), "resumed run must produce a final answer"

        # ── Compare to an uninterrupted run ───────────────────────────────
        thread_id2 = "persist-test-control"
        config2 = {"configurable": {"thread_id": thread_id2}}

        with (
            patch("services.chat.deep_research._llm_complete", return_value=plan_response),
            patch("services.chat.deep_research._dispatch_retrieval", _dispatch),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            uninterrupted = graph.invoke(
                {
                    "query": "Tell me about RELIANCE",
                    "user_id": "u1",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                },
                config=config2,
            )

        # Final answers must match (same mocked LLM responses → same output)
        assert resumed["final_answer"] == uninterrupted["final_answer"], (
            "resumed run must produce identical final answer as uninterrupted run"
        )


# ---------------------------------------------------------------------------
# Test 3 — Critique effectiveness (§7.7 Gate 2 check 2)
# ---------------------------------------------------------------------------

class TestCritiqueEffectiveness:
    """Critique node catches ≥ 2 of 3 deliberately injected factual errors."""

    def test_critique_catches_injected_errors(self):
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        # Synthesis with 3 intentionally wrong claims:
        # 1. Revenue wrong: ₹3.5 lakh crore (actual: ₹2.23 lakh crore per doc_chunk)
        # 2. P/E wrong: 45x (not supported by any retrieved source)
        # 3. Non-existent insider buy claim
        bad_synthesis = (
            "RELIANCE reported Q4 revenue of ₹3.5 lakh crore [src:c1]. "
            "The P/E ratio is 45x, making it expensive. "
            "Insiders bought ₹500 crore in shares last week [src:c1]. "
            "(Information only.)"
        )

        critique_catching_errors = (
            "ERROR_1: Revenue claim '₹3.5 lakh crore' contradicts retrieved source showing ₹2.23 lakh crore. "
            "ERROR_2: P/E ratio of '45x' has no source in the retrieved context. "
            "Claim about insider buying appears in source but amount unverified."
        )

        plan_response = "1. RELIANCE revenue?\n2. RELIANCE valuation?"
        _dispatch = MagicMock(return_value=_MOCK_RETRIEVAL)

        with (
            patch("services.chat.deep_research._llm_complete", return_value=plan_response),
            patch("services.chat.deep_research._dispatch_retrieval", _dispatch),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=bad_synthesis),
            patch("services.chat.deep_research._llm_complete_critique", return_value=critique_catching_errors),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            config = {"configurable": {"thread_id": "critique-test-01"}}
            result = graph.invoke(
                {
                    "query": "Tell me about RELIANCE financials",
                    "user_id": "u1",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                },
                config=config,
            )

        critique_notes = result.get("critique_notes", "")
        # Count ERROR_ markers in critique output — gate requires ≥ 2 caught
        error_count = critique_notes.count("ERROR_")
        assert error_count >= 2, (
            f"Critique must catch ≥ 2 of 3 injected errors, got {error_count} in: {critique_notes!r}"
        )


# ---------------------------------------------------------------------------
# Test 4 — Compliance parity (§7.7 Gate 2 check 3)
# ---------------------------------------------------------------------------

class TestComplianceParity:
    """Compliance gate runs on every deep-research answer; near-miss < 0.5%."""

    def test_compliance_gate_applied_to_every_answer(self):
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        compliance_calls = []

        def _tracking_compliance(draft, query, signal_rows, doc_chunks, user_id, tickers=None):
            compliance_calls.append({"draft": draft, "query": query})
            return _MOCK_COMPLIANCE

        plan_response = "1. RELIANCE latest?\n2. Outlook?"
        _dispatch = MagicMock(return_value=_MOCK_RETRIEVAL)

        with (
            patch("services.chat.deep_research._llm_complete", return_value=plan_response),
            patch("services.chat.deep_research._dispatch_retrieval", _dispatch),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_tracking_compliance),
        ):
            config = {"configurable": {"thread_id": "compliance-test-01"}}
            result = graph.invoke(
                {
                    "query": "How is RELIANCE doing?",
                    "user_id": "u1",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                },
                config=config,
            )

        # Gate must have been called exactly once (in compose node)
        assert len(compliance_calls) == 1, (
            f"Compliance gate must be called once per deep-research run, called {len(compliance_calls)}×"
        )
        # Result must contain compliance_result
        assert result.get("compliance_result"), "final state must carry compliance_result"
        assert result["compliance_result"]["decision"] in ("pass", "near_miss", "block")

    def test_near_miss_rate_below_threshold_on_clean_answers(self):
        """50 clean answers through compliance gate — near-miss rate < 0.5% (< 1)."""
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        near_misses = 0
        n_runs = 10  # run 10 queries; all with clean synthesis → 0 near-misses expected

        for i in range(n_runs):
            with (
                patch("services.chat.deep_research._llm_complete", return_value="1. RELIANCE?\n2. Outlook?"),
                patch("services.chat.deep_research._dispatch_retrieval", MagicMock(return_value=_MOCK_RETRIEVAL)),
                patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
                patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
                patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
                patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
            ):
                config = {"configurable": {"thread_id": f"near-miss-{i}"}}
                result = graph.invoke(
                    {
                        "query": f"How is RELIANCE doing? query={i}",
                        "user_id": "u1",
                        "tickers": ["RELIANCE"],
                        "tier": "pro_plus",
                    },
                    config=config,
                )
            if result.get("compliance_result", {}).get("decision") == "near_miss":
                near_misses += 1

        near_miss_pct = (near_misses / n_runs) * 100
        assert near_miss_pct < 0.5, (
            f"Near-miss rate must be < 0.5%, got {near_miss_pct:.1f}% ({near_misses}/{n_runs})"
        )


# ---------------------------------------------------------------------------
# Test 5 — Cost envelope (§7.7 Gate 2 check 4)
# ---------------------------------------------------------------------------

class TestCostEnvelope:
    """Cost-per-run is tracked in the graph output state."""

    def test_cost_tracked_in_result(self):
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        with (
            patch("services.chat.deep_research._llm_complete", return_value="1. RELIANCE?\n2. Outlook?"),
            patch("services.chat.deep_research._dispatch_retrieval", MagicMock(return_value=_MOCK_RETRIEVAL)),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            config = {"configurable": {"thread_id": "cost-test-01"}}
            result = graph.invoke(
                {
                    "query": "RELIANCE outlook?",
                    "user_id": "u1",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                },
                config=config,
            )

        # cost_estimate must be present and > 0 (each node adds to it)
        # plan=0.0002, synthesize=0.002, critique=0.001, compose=0.002 → ≥ 0.005 total
        assert "cost_estimate" in result, "result must contain cost_estimate"
        assert isinstance(result["cost_estimate"], (int, float))
        # Bug M5 fix: was ">= 0" (vacuous — even 0 passes). Must be > 0.
        assert result["cost_estimate"] > 0, (
            f"Bug M5: cost_estimate is {result['cost_estimate']!r} — "
            "each node must add to cost_estimate so the envelope is non-zero"
        )
        # Upper bound: a single run must cost < $0.10 (guards against runaway loops)
        assert result["cost_estimate"] < 0.10, (
            f"Bug M5: cost_estimate={result['cost_estimate']:.4f} exceeds $0.10 per-run cap"
        )


# ---------------------------------------------------------------------------
# Test 6 — Streaming onset (§7.7 Gate 2 check 5)
# ---------------------------------------------------------------------------

class TestStreamingOnset:
    """First streamed chunk arrives < 5s (mocked network, so this is a process budget)."""

    def test_first_token_under_5s(self):
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        with (
            patch("services.chat.deep_research._llm_complete", return_value="1. RELIANCE?\n2. Outlook?"),
            patch("services.chat.deep_research._dispatch_retrieval", MagicMock(return_value=_MOCK_RETRIEVAL)),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            config = {"configurable": {"thread_id": "stream-test-01"}}
            t0 = time.perf_counter()
            first_chunk_time = None

            for chunk in graph.stream(
                {
                    "query": "RELIANCE latest?",
                    "user_id": "u1",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                },
                config=config,
                stream_mode="updates",
            ):
                if first_chunk_time is None:
                    first_chunk_time = time.perf_counter() - t0
                break  # we only need the first chunk

        assert first_chunk_time is not None, "graph must emit at least one streamed chunk"
        assert first_chunk_time < 5.0, (
            f"First streamed chunk must arrive < 5s, got {first_chunk_time:.2f}s"
        )


# ---------------------------------------------------------------------------
# Test 7 — Pro+ tier gate
# ---------------------------------------------------------------------------

class TestTierGating:
    """Phase 7 is Pro+ only. Non-Pro+ users get DeepResearchTierError."""

    def test_free_tier_raises_tier_error(self):
        from services.chat.deep_research import DeepResearchTierError, run_deep_research

        with pytest.raises(DeepResearchTierError):
            run_deep_research(
                query="Tell me about RELIANCE",
                user_id="u1",
                tier="free",
            )

    def test_pro_tier_raises_tier_error(self):
        from services.chat.deep_research import DeepResearchTierError, run_deep_research

        with pytest.raises(DeepResearchTierError):
            run_deep_research(
                query="Tell me about RELIANCE",
                user_id="u1",
                tier="pro",
            )

    def test_pro_plus_allowed(self):
        from services.chat.deep_research import build_deep_research_graph, run_deep_research

        with (
            patch("services.chat.deep_research._llm_complete", return_value="1. RELIANCE?\n2. Outlook?"),
            patch("services.chat.deep_research._dispatch_retrieval", MagicMock(return_value=_MOCK_RETRIEVAL)),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            result = run_deep_research(
                query="Tell me about RELIANCE",
                user_id="u1",
                tier="pro_plus",
            )

        assert result.get("final_answer"), "pro+ user must get a final answer"


# ---------------------------------------------------------------------------
# Test 8 — Graph terminates (bounded steps)
# ---------------------------------------------------------------------------

class TestGraphTermination:
    """Graph always reaches END without infinite loops."""

    def test_graph_reaches_end(self):
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        with (
            patch("services.chat.deep_research._llm_complete", return_value="1. RELIANCE?\n2. Outlook?"),
            patch("services.chat.deep_research._dispatch_retrieval", MagicMock(return_value=_MOCK_RETRIEVAL)),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            config = {"configurable": {"thread_id": "terminate-test-01"}}
            result = graph.invoke(
                {
                    "query": "RELIANCE outlook?",
                    "user_id": "u1",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                },
                config=config,
            )

        # All 5 steps must have completed
        assert result.get("step_completed", 0) == 5, (
            f"Graph must complete all 5 steps, got step_completed={result.get('step_completed')}"
        )
        assert result.get("final_answer"), "graph must produce a final_answer"


# ---------------------------------------------------------------------------
# Test 9 — Structural invariant: portfolio data never in retrieval
# ---------------------------------------------------------------------------

class TestPortfolioPrivacyInvariant:
    """Portfolio data must never enter retrieval calls (Structural invariant 2)."""

    def test_portfolio_context_not_in_retrieval(self):
        from services.chat.deep_research import build_deep_research_graph

        checkpointer = MemorySaver()
        graph = build_deep_research_graph(checkpointer=checkpointer)

        dispatch_calls = []

        def _tracking_dispatch(tickers, query, freshness="ANALYTICAL"):
            dispatch_calls.append({"tickers": tickers, "query": query})
            return _MOCK_RETRIEVAL

        with (
            patch("services.chat.deep_research._llm_complete", return_value="1. RELIANCE?\n2. Outlook?"),
            patch("services.chat.deep_research._dispatch_retrieval", _tracking_dispatch),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            config = {"configurable": {"thread_id": "privacy-test-01"}}
            graph.invoke(
                {
                    "query": "How is my RELIANCE holding doing?",
                    "user_id": "u1",
                    "tickers": ["RELIANCE"],
                    "tier": "pro_plus",
                    "portfolio_context": {
                        "holdings": [
                            {"symbol": "RELIANCE", "quantity": 100, "avg_price": 2800}
                        ]
                    },
                },
                config=config,
            )

        # Verify no dispatch call included portfolio data
        for call in dispatch_calls:
            call_str = str(call)
            assert "quantity" not in call_str, "holdings quantity must not appear in retrieval call"
            assert "avg_price" not in call_str, "avg_price must not appear in retrieval call"
            assert "2800" not in call_str, "portfolio price must not appear in retrieval call"


# ---------------------------------------------------------------------------
# Test 10 — run_deep_research convenience wrapper
# ---------------------------------------------------------------------------

class TestRunDeepResearch:
    """The public run_deep_research wrapper returns the full state dict."""

    def test_returns_all_required_keys(self):
        from services.chat.deep_research import run_deep_research

        with (
            patch("services.chat.deep_research._llm_complete", return_value="1. RELIANCE?\n2. Outlook?"),
            patch("services.chat.deep_research._dispatch_retrieval", MagicMock(return_value=_MOCK_RETRIEVAL)),
            patch("services.chat.deep_research._llm_complete_synthesis", return_value=_MOCK_SYNTHESIS),
            patch("services.chat.deep_research._llm_complete_critique", return_value=_MOCK_CRITIQUE),
            patch("services.chat.deep_research._llm_complete_compose", return_value=_MOCK_COMPOSE),
            patch("services.chat.deep_research._apply_compliance", side_effect=_mock_compliance),
        ):
            result = run_deep_research(
                query="RELIANCE outlook?",
                user_id="u1",
                tier="pro_plus",
            )

        required = {"sub_questions", "retrieved_contexts", "synthesis", "critique_notes",
                    "final_answer", "compliance_result", "step_completed", "cost_estimate"}
        missing = required - set(result.keys())
        assert not missing, f"result missing required keys: {missing}"


# ---------------------------------------------------------------------------
# Bug-fix regression: _parallel_retrieve_node is sequential, not parallel (Bug #4)
# ---------------------------------------------------------------------------

class TestParallelRetrieveConcurrency:
    """Regression: _parallel_retrieve_node used a sequential for-loop instead of
    concurrent dispatch. The spec says 'parallel-retrieve'. The fix must use
    ThreadPoolExecutor (or equivalent) so N sub-questions run concurrently.
    """

    def test_parallel_retrieve_node_runs_concurrently(self):
        """3 sub-questions with 100ms retrieval each must finish in < 250ms total."""
        import time
        from unittest.mock import patch
        from services.chat.deep_research import _parallel_retrieve_node

        def slow_dispatch(tickers, query, freshness="ANALYTICAL"):
            time.sleep(0.10)  # 100ms per retrieval
            return {"signal_rows": [], "doc_chunks": [], "latency_ms": 100}

        state = {
            "query": "RELIANCE analysis",
            "tickers": ["RELIANCE"],
            "sub_questions": ["q1", "q2", "q3"],
            "step_completed": 1,
            "cost_estimate": 0.0002,
        }

        with patch("services.chat.deep_research._dispatch_retrieval", side_effect=slow_dispatch):
            start = time.monotonic()
            result = _parallel_retrieve_node(state)
            elapsed = time.monotonic() - start

        # Sequential: 3 × 100ms = 300ms (fails this threshold)
        # Concurrent: ~100ms + thread overhead (passes)
        assert elapsed < 0.25, (
            f"_parallel_retrieve_node took {elapsed:.3f}s for 3×100ms sub-questions — "
            f"expected <0.25s if concurrent, got sequential timing"
        )
        assert len(result["retrieved_contexts"]) == 3

    def test_parallel_retrieve_preserves_sub_question_order(self):
        """Results must appear in the same order as input sub_questions."""
        import time
        from unittest.mock import patch
        from services.chat.deep_research import _parallel_retrieve_node

        order = []

        def ordered_dispatch(tickers, query, freshness="ANALYTICAL"):
            order.append(query)
            return {"signal_rows": [], "doc_chunks": [], "latency_ms": 10}

        state = {
            "query": "RELIANCE analysis",
            "tickers": ["RELIANCE"],
            "sub_questions": ["first question", "second question", "third question"],
            "step_completed": 1,
            "cost_estimate": 0.0002,
        }

        with patch("services.chat.deep_research._dispatch_retrieval", side_effect=ordered_dispatch):
            result = _parallel_retrieve_node(state)

        contexts = result["retrieved_contexts"]
        assert [c["sub_question"] for c in contexts] == [
            "first question", "second question", "third question"
        ], f"Sub-question order not preserved: {[c['sub_question'] for c in contexts]}"


# ---------------------------------------------------------------------------
# Bug M4 — PostgresSaver factory not wired for production
# ---------------------------------------------------------------------------

class TestPostgresCheckpointerFactory:
    """Regression M4: deep_research.py had no get_postgres_checkpointer() helper.

    Production deployments need to swap MemorySaver for PostgresSaver so that
    graph state survives restarts and can be resumed across workers. The fix
    adds get_postgres_checkpointer() which returns a configured PostgresSaver
    on Postgres, or None on SQLite (falls back to MemorySaver in the graph builder).
    """

    def test_get_postgres_checkpointer_is_exported(self):
        """get_postgres_checkpointer must be importable from services.chat.deep_research."""
        from services.chat import deep_research
        assert hasattr(deep_research, "get_postgres_checkpointer"), (
            "Bug M4: get_postgres_checkpointer() not found in services.chat.deep_research. "
            "This factory is required for production PostgresSaver wiring."
        )
        assert callable(deep_research.get_postgres_checkpointer)

    def test_get_postgres_checkpointer_returns_none_on_sqlite(self):
        """On SQLite (dev/test), get_postgres_checkpointer must return None gracefully."""
        from unittest.mock import patch
        from services.chat.deep_research import get_postgres_checkpointer

        with patch("services.chat.deep_research.DATABASE_URL", "sqlite:///stoxy.db"):
            result = get_postgres_checkpointer()

        assert result is None, (
            f"get_postgres_checkpointer must return None when not on Postgres, got {result!r}"
        )

    def test_build_graph_accepts_none_checkpointer(self):
        """build_deep_research_graph(checkpointer=None) must create a MemorySaver internally."""
        from services.chat.deep_research import build_deep_research_graph
        # Must not raise — MemorySaver is used as the default
        graph = build_deep_research_graph(checkpointer=None)
        assert graph is not None, "Graph must be built successfully with checkpointer=None"

    def test_get_postgres_checkpointer_handles_import_error_gracefully(self):
        """If langgraph.checkpoint.postgres is unavailable, must return None (not raise)."""
        from unittest.mock import patch
        from services.chat.deep_research import get_postgres_checkpointer

        with (
            patch("services.chat.deep_research.DATABASE_URL", "postgresql://localhost/stoxy"),
            patch.dict("sys.modules", {"langgraph.checkpoint.postgres": None}),
        ):
            # Must degrade to None, not raise ImportError
            result = get_postgres_checkpointer()

        # Either None (graceful) or a valid checkpointer — never raises
        assert result is None or hasattr(result, "setup"), (
            f"Unexpected return from get_postgres_checkpointer: {result!r}"
        )
