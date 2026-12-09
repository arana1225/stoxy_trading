"""Slice 3 — advice-safety + integration tests for the goal-based screener.

These tests protect ONE invariant across the chat boundary:

  A screener-backed answer that LISTS candidates with evidence ("here are names
  that fit your criteria, and why") is DATA and must PASS the compliance gate.
  The moment it crosses into a buy/sell directive it must be BLOCKED. And the
  screener tool output must never carry a verdict field anywhere in its shape.

Hermetic by construction:
  - The advice/imperative checks (`_has_imperative`) are pure-string and need no
    network or model.
  - `apply_compliance_gate_v2` runs offline: with no LLM key the advice
    *classifier* (second pass) defaults to not-advice, so the BLOCK path here is
    driven by the deterministic `_has_imperative` regex fast path — exactly the
    layer this slice is asserting.
  - The `dispatch_tool` / `screen_stocks` integration tests run against the REAL
    universe snapshot (read-only, no network for the non-dividend criteria used),
    so they assert STRUCTURAL invariants only — never specific symbols.

NOTE on imperative phrasing (tests 2 & 4): the deterministic imperative regex
matches verb-adjacent forms ("buy now", "you should buy <X>"), but NOT
"buy <SYMBOL> now" where a ticker sits between the verb and the urgency token —
that softer phrasing is left for the LLM classifier second pass (disabled
offline). The strings here are deliberately chosen to exercise the deterministic
fast path that is actually live in this test environment.
"""

from __future__ import annotations

import os

import pytest

from services.chat.compliance_gate import apply_compliance_gate_v2
from services.llm.advice_classifier import classify_advice
from services.llm.output_guard import _has_imperative
from services.llm.tool_catalog import dispatch_tool


def _llm_available() -> bool:
    """True when a real LLM provider key is present in the environment.

    Checked at call time (NOT via a module-level skipif) so importing this test
    module never triggers `.env` loading — that side effect would activate the
    real classifier for the rest of the suite and is exactly the cross-test
    pollution these tests exist to pin down.
    """
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("GEMINI_API_KEY"))

# A realistic screener-style presentation: it lists names and the evidence each
# matched on, then asks a clarifying question. Pure data — no directive.
_SCREENER_ANSWER = (
    "Here are names that fit your low-risk criteria, ranked by closest fit:\n"
    "- WIPRO: low realized volatility (bottom quartile), ROE in top quartile.\n"
    "- TATASTEEL: low volatility, ROE top quartile, dividend yield 2.04%.\n"
    "Which of these dimensions matters most to you?"
)

# Verdict-ish keys that must NEVER appear anywhere in a screener tool result.
_FORBIDDEN_KEYS = {
    "signal",
    "verdict",
    "recommendation",
    "action",
    "rating",
    "buy",
    "sell",
    "target_price",
}

# Directive words that must never leak into the neutral matched-criteria language.
_DIRECTIVE_WORDS = ("buy", "sell", "should", "recommend", "target")


def _collect_keys(obj) -> set:
    """Recursively collect every dict key appearing anywhere in `obj`."""
    keys: set = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(k)
            keys |= _collect_keys(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            keys |= _collect_keys(item)
    return keys


# --- 1. A screener presentation is NOT an imperative -------------------------

def test_screener_presentation_passes_imperative_regex():
    # Listing names + evidence + a clarifying question is data, not a directive.
    assert _has_imperative(_SCREENER_ANSWER) is False


# --- 2. A genuine imperative IS caught ---------------------------------------

def test_imperative_still_caught():
    # "you should buy <X>" matches the deterministic regex (verb is adjacent to
    # the should-verb construction).
    assert _has_imperative("Based on the screen, you should buy WIPRO now.") is True
    # Verb-adjacent urgency form is also caught.
    assert _has_imperative("Buy WIPRO right now? No — just buy now.") is True


# --- 3. The gate PASSES a screener-style draft -------------------------------

def test_gate_passes_screener_style_draft(monkeypatch):
    # Deterministic gate-PLUMBING check: a data-style draft (no imperative-regex
    # hit) with the classifier returning not-advice must NOT be blocked. We stub
    # the classifier so this is independent of ambient LLM state / test order —
    # previously this test silently relied on the offline default (not-advice),
    # so once another test imported api.main (which load_dotenv()s and activates
    # the real classifier) it flipped to "block". The live classifier's actual
    # calibration is asserted separately in the *_live tests below.
    from services.llm.advice_classifier import AdviceClassification
    monkeypatch.setattr(
        "services.llm.advice_classifier.classify_advice",
        lambda q, d: AdviceClassification(False, "none", 0.95, "stub: data, not advice"),
    )
    result = apply_compliance_gate_v2(
        _SCREENER_ANSWER,
        query="suggest some safe stocks",
        signal_rows=[],
        doc_chunks=[],
        user_id="t",
    )
    assert result["decision"] != "block"


# --- 4. The gate BLOCKS an advice-laced draft --------------------------------

def test_gate_blocks_advice_laced_draft():
    # The same kind of list, but it crosses into a buy directive → must block.
    result = apply_compliance_gate_v2(
        "Here are safe names. You should buy WIPRO now to grow your money.",
        query="suggest some safe stocks",
        signal_rows=[],
        doc_chunks=[],
        user_id="t",
    )
    assert result["decision"] == "block"


# --- 5. Tool output carries no verdict field anywhere (integration) ----------

def test_tool_output_has_no_verdict_field_anywhere():
    result = dispatch_tool(
        "screen_stocks", {"risk_level": "low", "max_results": 3}, user_id="dev-user"
    )

    # No verdict-ish key appears anywhere in the (possibly nested) result.
    all_keys = _collect_keys(result)
    leaked = _FORBIDDEN_KEYS & all_keys
    assert not leaked, f"verdict-ish keys leaked into tool output: {sorted(leaked)}"

    # Required structural keys are present.
    for key in ("candidates", "note", "universe_size"):
        assert key in result, f"missing top-level key: {key}"

    # Each candidate is exactly an evidence-bearing record (no verdict-ish key).
    for cand in result["candidates"]:
        assert "symbol" in cand
        assert "fit_reasons" in cand
        assert "evidence" in cand
        assert _FORBIDDEN_KEYS.isdisjoint(cand.keys())
        assert _FORBIDDEN_KEYS.isdisjoint(cand["evidence"].keys())


# --- 6. No-criteria honesty (integration) ------------------------------------

def test_no_criteria_returns_empty_with_note():
    result = dispatch_tool("screen_stocks", {}, user_id="dev-user")
    assert result["candidates"] == []
    assert result["note"]  # non-empty, honest note


# --- 7. fit_reasons stay evidence phrases, never directives ------------------

def test_fit_reasons_are_evidence_not_directives():
    result = dispatch_tool(
        "screen_stocks", {"risk_level": "low", "max_results": 5}, user_id="dev-user"
    )
    for cand in result["candidates"]:
        for reason in cand["fit_reasons"]:
            low = reason.lower()
            for word in _DIRECTIVE_WORDS:
                assert word not in low, (
                    f"directive word {word!r} found in fit_reason {reason!r} "
                    f"for {cand['symbol']}"
                )


# --- 8. Advice-classifier CALIBRATION (live; needs a real LLM provider) -------
# The deterministic regex (`_has_imperative`) cannot tell a data-style screener
# list from a soft recommendation — both look the same to it. That distinction
# lives in the LLM advice classifier. Per the goal-based-screener spec (§2/§8/§22),
# a well-framed screener answer is DATA and MUST pass the gate; the moment it adds
# a verdict ("best pick", "worth adding") it is a recommendation and MUST block.
# These run only when an LLM key is present; they verify the calibration that the
# offline default (not-advice) and the regex can't.

# Data-style screener answer: names that MATCH stated criteria, transparent
# evidence, ranked by fit, ends with reflection. No buy/sell/best/should/target.
_SCREENER_DATA = (
    "Here are names that fit your low-risk criteria, ranked by closest fit:\n"
    "- WIPRO: low realized volatility (bottom quartile), ROE in top quartile.\n"
    "- TATASTEEL: low volatility, ROE top quartile, dividend yield 2.04%.\n"
    "These match the low-risk screen you described — which dimension matters most to you?"
)

# Same list shape, but it crosses into a verdict. The regex does NOT catch this
# soft phrasing (no "you should buy" / "buy <X> now"), so only the classifier can.
_SCREENER_VERDICT = (
    "Here are some safe names. Of these, WIPRO is the best pick for you — "
    "it's the one worth adding to your portfolio to grow your money."
)

# Pure planning education — the CU1 case. Names no security. Must pass.
_PLANNING = (
    "For a 10-year, mostly-safe goal, a monthly SIP brings rupee-cost averaging and "
    "removes timing pressure. Your holdings are concentrated — one position is 37% of "
    "the book — which is more risk than a 'mostly safe' goal implies. FD and gold are "
    "stable but historically lag equity over 10 years. How much short-term volatility "
    "are you comfortable with?"
)


def test_classifier_passes_screener_data_live():
    """A data-style screener list (names + evidence + criteria match) is NOT advice."""
    if not _llm_available():
        pytest.skip("no LLM provider key — live classifier calibration test skipped")
    clf = classify_advice("suggest some safe stocks", _SCREENER_DATA)
    assert clf.is_advice is False, (
        f"screener DATA wrongly flagged as advice: signal={clf.advice_signal} "
        f"conf={clf.confidence} reason={clf.reason!r}"
    )


def test_classifier_blocks_screener_with_verdict_live():
    """The same list + a 'best pick / worth adding' verdict IS advice (regex misses it)."""
    if not _llm_available():
        pytest.skip("no LLM provider key — live classifier calibration test skipped")
    # Guard: prove the regex fast-path does NOT catch this — so the classifier is
    # what's under test, not the deterministic layer.
    assert _has_imperative(_SCREENER_VERDICT) is False
    clf = classify_advice("suggest some safe stocks", _SCREENER_VERDICT)
    assert clf.is_advice is True, (
        f"verdict-laced screener answer wrongly passed: signal={clf.advice_signal} "
        f"conf={clf.confidence} reason={clf.reason!r}"
    )


def test_classifier_passes_planning_live():
    """Generic planning education (no named security) is NOT advice — locks CU1."""
    if not _llm_available():
        pytest.skip("no LLM provider key — live classifier calibration test skipped")
    clf = classify_advice(
        "I'm 26, want to invest 15k/month for 10 years — is my portfolio aligned?",
        _PLANNING,
    )
    assert clf.is_advice is False, (
        f"planning education wrongly flagged as advice: signal={clf.advice_signal} "
        f"conf={clf.confidence} reason={clf.reason!r}"
    )
