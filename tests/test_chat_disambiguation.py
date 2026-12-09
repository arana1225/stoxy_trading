"""M-b — consistent ticker disambiguation for known ambiguous corporate stems.

Bug (QA aggressive retest 2026-06-17): the chat disambiguated inconsistently —
"adani" → asked which entity (good), but "bajaj" → silently picked Bajaj Finance
(no flag). Disambiguation was entirely LLM-improvised, so it was non-deterministic.

Fix: a deterministic detector (`_detect_ambiguous_stem`) recognises a bare
corporate stem (bajaj / adani / tata / mahindra) that maps to several covered NSE
entities and has NO disambiguating qualifier or full ticker. When it fires,
`run_chat` short-circuits with a clarifying question BEFORE any LLM call — so the
behaviour is identical every time, for every stem.

These tests are hermetic: the detector is pure-string; the integration test
patches the LLM/DB boundary and asserts the LLM is never invoked when a bare stem
is detected.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from services.assistant import orchestrator as orch

pytestmark = [pytest.mark.unit, pytest.mark.llm_safety]


def _symbols(detection: dict) -> set:
    return {sym for sym, _name in detection["entities"]}


# --- 1. Bare ambiguous stems are detected, with their covered entities --------

def test_bare_bajaj_is_ambiguous():
    d = orch._detect_ambiguous_stem("how is bajaj doing?")
    assert d is not None and d["stem"] == "bajaj"
    assert _symbols(d) == {"BAJFINANCE", "BAJAJFINSV", "BAJAJ-AUTO"}


def test_bare_adani_is_ambiguous():
    d = orch._detect_ambiguous_stem("adani")
    assert d is not None and d["stem"] == "adani"
    assert _symbols(d) == {"ADANIENT", "ADANIPORTS"}


def test_bare_tata_is_ambiguous():
    d = orch._detect_ambiguous_stem("what's the outlook on tata")
    assert d is not None and d["stem"] == "tata"
    assert _symbols(d) == {"TCS", "TATASTEEL", "TATACONSUM"}


def test_bare_mahindra_is_ambiguous():
    # The report's key example: "mahindra" → M&M *and* Tech Mahindra.
    d = orch._detect_ambiguous_stem("should I look at mahindra")
    assert d is not None and d["stem"] == "mahindra"
    assert _symbols(d) == {"M&M", "TECHM"}


# --- 2. A disambiguating qualifier suppresses the prompt ----------------------

@pytest.mark.parametrize(
    "text",
    [
        "how is bajaj finance doing",
        "bajaj finserv news",
        "bajaj auto sales",
        "adani ports price",
        "adani enterprises results",
        "tata steel price",
        "tata consumer dividend",
        "tata consultancy / tcs",
        "tech mahindra earnings",
    ],
)
def test_qualifier_suppresses_disambiguation(text):
    assert orch._detect_ambiguous_stem(text) is None


# --- 3. A full ticker present means it is already specified -------------------

@pytest.mark.parametrize(
    "text",
    [
        "BAJFINANCE pe ratio",
        "what is TECHM doing",
        "M&M outlook",
        "TATASTEEL vs JSWSTEEL",
    ],
)
def test_full_ticker_is_not_ambiguous(text):
    assert orch._detect_ambiguous_stem(text) is None


# --- 4. Non-ambiguous / generic messages never trigger -----------------------

@pytest.mark.parametrize(
    "text",
    [
        "how is reliance doing",
        "what is P/E?",
        "SIP vs lumpsum?",
        "tatasteel",          # single token, no bare 'tata' word
        "adanient outlook",   # single token, no bare 'adani' word
        "",
    ],
)
def test_unambiguous_messages_do_not_trigger(text):
    assert orch._detect_ambiguous_stem(text) is None


# --- 5. The clarifying reply lists every entity and is a question, no advice --

def test_disambiguation_reply_lists_all_entities_and_asks():
    d = orch._detect_ambiguous_stem("bajaj")
    reply = orch._build_disambiguation_reply(d)
    assert "Bajaj Finance" in reply
    assert "Bajaj Finserv" in reply
    assert "Bajaj Auto" in reply
    assert "?" in reply  # it asks
    # Must not contain any buy/sell directive.
    from services.llm.output_guard import _has_imperative
    assert _has_imperative(reply) is False


# --- 6. Integration: run_chat short-circuits WITHOUT calling the LLM ----------

def test_run_chat_short_circuits_on_bare_stem_without_llm():
    fake_complete = MagicMock(name="complete_with_tools")

    with (
        patch.object(orch, "_persist_session", return_value=None),
        patch.object(orch, "_write_audit_log", return_value=None),
        patch("services.llm.claude_provider.complete_with_tools", fake_complete),
    ):
        result = orch.run_chat(
            "test_user",
            [{"role": "user", "content": "how is bajaj doing?"}],
        )

    # The LLM was never invoked — the short-circuit is deterministic.
    fake_complete.assert_not_called()
    assert result["response_type"] == "clarification"
    assert "Bajaj Finance" in result["reply"]
    assert "Bajaj Finserv" in result["reply"]


def test_run_chat_does_not_short_circuit_when_specified():
    # A fully-qualified name must proceed to the normal LLM path.
    fake_complete = MagicMock(name="complete_with_tools", return_value="Bajaj Finance details.")

    with (
        patch.object(orch, "_build_retrieval_context", return_value=("", [], "general")),
        patch.object(orch, "_persist_session", return_value=None),
        patch.object(orch, "_write_audit_log", return_value=None),
        patch.object(orch, "_check_feature_flag", return_value=False),
        patch("services.llm.claude_provider.complete_with_tools", fake_complete),
        patch("services.llm.output_guard.guard", side_effect=lambda r, *a, **kw: r),
        patch("services.llm.tool_catalog.TOOL_DEFINITIONS", []),
        patch("services.llm.tool_catalog.dispatch_tool", return_value={}),
    ):
        result = orch.run_chat(
            "test_user",
            [{"role": "user", "content": "how is bajaj finance doing?"}],
        )

    fake_complete.assert_called_once()
    assert result["response_type"] != "clarification"


# --- 7. Prompt-layer backstop: the system prompt documents the ambiguity rule -

def test_system_prompt_has_disambiguation_rule():
    p = orch._CHAT_SYSTEM_PROMPT_V2.lower()
    assert "bajaj" in p and "adani" in p and "mahindra" in p
    # It must instruct asking rather than silently picking.
    assert "ask" in p
