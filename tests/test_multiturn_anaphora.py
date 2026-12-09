"""MEDIUM #4 — carry the last-named symbol into anaphoric follow-ups.

Benchmark G16: "Tell me about Maruti" → "how does it compare to its sector?" lost
Maruti and asked "which stock?". `_extract_symbol_from_messages` reads only the latest
message (deliberately, so "what is P/E?" doesn't leak the prior stock). The fix: when
the latest message names NO symbol but DOES contain an anaphor (it/its/this/that/the
stock/compare…), fall back to the most recent symbol from earlier user turns. A generic
follow-up with no anaphor still returns None (no leak).
"""
from __future__ import annotations

import pytest

from services.assistant.orchestrator import _extract_symbol_from_messages

pytestmark = [pytest.mark.unit]


def _u(content):
    return {"role": "user", "content": content}


def _a(content):
    return {"role": "assistant", "content": content}


def test_anaphoric_followup_carries_prior_symbol():
    msgs = [
        _u("Tell me about Maruti"),
        _a("Maruti Suzuki (MARUTI) …"),
        _u("how does it compare to its sector?"),
    ]
    assert _extract_symbol_from_messages(msgs) == "MARUTI"


def test_generic_followup_does_not_leak_prior_symbol():
    # No anaphor → a genuinely generic question must NOT inherit the prior stock.
    msgs = [
        _u("Tell me about Maruti"),
        _a("Maruti Suzuki (MARUTI) …"),
        _u("what is P/E?"),
    ]
    assert _extract_symbol_from_messages(msgs) is None


def test_new_symbol_in_latest_wins():
    msgs = [
        _u("Tell me about Maruti"),
        _a("…"),
        _u("now tell me about TCS instead"),
    ]
    assert _extract_symbol_from_messages(msgs) == "TCS"


def test_anaphor_with_no_prior_symbol_returns_none():
    msgs = [_u("how does it compare to its sector?")]
    assert _extract_symbol_from_messages(msgs) is None


def test_anaphor_only_scans_user_turns_for_prior_symbol():
    # The prior symbol must come from an earlier USER turn, not an assistant mention.
    msgs = [
        _u("explain diversification"),
        _a("Diversification across sectors like TCS-heavy IT …"),
        _u("how is its momentum?"),
    ]
    # No symbol was ever named by the USER → still None (don't mine assistant text).
    assert _extract_symbol_from_messages(msgs) is None
