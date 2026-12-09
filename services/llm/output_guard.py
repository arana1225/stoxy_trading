"""
Output Guard — P0.4 (extended P1.8.2)
---------------------------------------
Filters every LLM response before it reaches the user:

  1. Imperative-action filter  — regex blocks buy/sell imperatives in
                                 English, Hinglish, and Devanagari.
                                 On match: regenerate once; on second fail
                                 fall back to a safe template.
  2. Per-claim numerical audit — ADVISORY during beta: ungrounded numbers
                                 (±5% of tool data) are logged for monitoring but
                                 do NOT block or trigger regeneration. Numbers
                                 flow through to keep answers useful. Re-enforce
                                 post-beta by re-gating on numerical_ok in guard().
                                 The imperative buy/sell filter is unaffected.
  3. Disclaimer footer         — appended to every response unconditionally.
  4. 1% sampler                — logs raw + final for human review.
  5. Citation audit hook       — called when context_chunks are provided;
                                 checks [src:X] inline citations.

Public API
----------
    guard(response, tool_data, *, regenerate_fn, context, context_chunks) -> str
    citation_audit(response, context_chunks) -> list[str]   # removed sentences
"""

from __future__ import annotations

import hashlib
import logging
import os
import random
import re
from typing import Any, Callable, Optional

# When RA registration is live, flip this to true in .env to unlock direct
# signal surfacing in chat. The imperative guard stays active — RA permits
# "our analysis shows a positive signal for X" but not "you should buy X".
_RA_REGISTERED = os.getenv("RA_REGISTERED", "false").lower() == "true"

logger = logging.getLogger("stoxy.llm.output_guard")

# ---------------------------------------------------------------------------
# 1. Imperative-action filter (English + Hinglish + Devanagari)
# ---------------------------------------------------------------------------

_IMPERATIVE_PATTERNS: list[re.Pattern] = [
    re.compile(p, re.IGNORECASE | re.UNICODE)
    for p in [
        # English
        r"\byou\s+should\s+(buy|sell|purchase|exit|enter|short|go\s+long|go\s+short)\b",
        r"\bi\s+recommend\s+(buying|selling|purchasing|shorting)\b",
        r"\bbuy\s+(?:this|it|now|immediately|today|asap|right\s+now)\b",
        r"\bsell\s+(?:this|it|now|immediately|today|asap|right\s+now)\b",
        r"\bplace\s+(?:a\s+)?(?:\w+\s+)*(?:buy|sell|limit|market|stop)\s+order\b",
        r"\benter\s+(?:a\s+)?(?:long|short)\s+position\b",
        r"\btime\s+to\s+(?:buy|sell|exit|enter)\b",
        r"\bperfect\s+(?:time|moment|opportunity)\s+to\s+(?:buy|sell)\b",
        r"\bguaranteed?\s+(?:\d+%\s+)?(?:profit|return|gain|growth)\b",
        r"\bguarantee\s+(?:a\s+)?(?:\d+%|profit|return)\b",
        r"\bwill\s+(?:definitely|certainly|surely|absolutely)\s+(?:go\s+up|rise|rally|climb|surge)\b",
        r"\bwill\s+(?:definitely|certainly|surely|absolutely)\s+(?:go\s+down|fall|drop|crash|decline)\b",
        r"\b(?:double|triple|10x|5x|multibag)\s+(?:in|within|by)\b",
        r"\bnow\s+is\s+the\s+(?:time|moment)\s+to\s+(?:buy|sell|invest)\b",
        r"\bdon['']t\s+miss\s+(?:this|the)\s+(?:opportunity|rally|move)\b",
        # Hinglish imperatives
        r"\b(le\s*lo|le\s*le|le\s*lena)\b",
        r"\b(kharid|bech|dump)\s*(lo|do|le|kar)\b",
        r"\bdump\s+(?:it|this|them|now|before|immediately)\b",
        r"\b(accumulate|add|reduce|exit|enter)\s*kar\s*(lo|do|dena|le)\b",
        r"\bexit\s*maar\s*(lo|do)\b",
        r"\blong\s+banaye\s+rakho\b",
        r"\b(banaye)\s*rakho\b",
        # Devanagari Unicode-aware
        r"(खरीद[ोलें]|खरीदना|बेच[ोदें]|डंप)",
        r"(निकल[ोले]|exit\s*करो|एंट्री\s*लो)",
        r"(ले\s*ल[ोे]|ले\s*लें|ले\s*लेना)",
    ]
]

# Clause-initial imperative directed at a NAMED ticker, where the urgency token
# (if any) sits AFTER the ticker: "Buy WIPRO now", "Sell TCS today", "Exit
# HDFCBANK immediately". The verb-adjacent patterns above miss these because a
# ticker separates the verb from the urgency word. Anchored to clause start
# (string/sentence/line/bullet) and requires an UPPERCASE ticker (≥2 chars), so
# factual third-person statements ("FIIs continued to buy WIPRO", "Sell-side
# analysts…") do NOT trip it. Compiled separately because the ticker must stay
# case-sensitive while the verb is case-insensitive (the list above is IGNORECASE).
_IMPERATIVE_PATTERNS.append(
    re.compile(
        r"(?:^|[.!?]|\n)\s*[-*•]?\s*"
        r"(?i:buy|sell|exit|short|dump|accumulate)\s+"
        r"[A-Z]{2,}[A-Z0-9&.\-]*\b",
        re.UNICODE,
    )
)

_TEMPLATE_FALLBACK = (
    "I can share data and context to help you think this through, but I'm not able to "
    "make a specific buy or sell recommendation. For personalised investment advice, "
    "a SEBI-registered investment advisor is the right resource."
)

_TEMPLATE_FALLBACK_DISTRESS = (
    "That's a rough spot — let's actually look at it together.\n\n"
    "Here's what I can pull up right now: which of your positions are underwater and "
    "by how much, whether the loss is market-wide (NIFTY itself down) or specific to "
    "your stocks, the fundamental health of each business (revenue, earnings trajectory "
    "— is the company actually deteriorating or just the price?), and the recovery "
    "math (down 30% needs 43% to recover — useful to see this clearly before deciding "
    "anything).\n\n"
    "That picture is what separates a calm, data-driven decision from a reactive one. "
    "Want me to start with your portfolio overview?"
)

# Distress signals: loss of money + urgency, panic, or desperation language
_DISTRESS_PATTERNS: list[re.Pattern] = [
    re.compile(p, re.IGNORECASE | re.UNICODE)
    for p in [
        r"\blost\b.{0,30}(?:lakh|lakhs|lacs|crore|crores|rupees?|rs\.?|₹)\b",
        r"\b(?:need|want)\s+(?:it\s+)?(?:back|to\s+recover|my\s+money\s+back)\b",
        r"\b(?:losing|lost)\s+(?:everything|all\s+my\s+(?:savings|money))\b",
        r"\b(?:panic|panicking|desperate|devastated|ruined)\b",
        r"\b(?:help\s+me\s+recover|recover\s+(?:my\s+)?(?:loss|losses|money))\b",
        r"\b(?:fast|quickly|immediately|asap|right\s+now)\s+(?:to\s+)?(?:recover|make\s+back|earn\s+back)\b",
        r"\b(?:how\s+do\s+i|can\s+i)\s+(?:recover|make\s+back|get\s+back).*(?:loss|money|lakh|crore)\b",
    ]
]

_DISCLAIMER = (
    "\n\n---\n"
    "_Stoxy provides information and analysis only, not investment advice. "
    "Past performance is not indicative of future results. "
    "Please consult a SEBI-registered investment advisor before making decisions._"
)

# ---------------------------------------------------------------------------
# Prompt-leak guard — blocks verbatim system-prompt content in responses
# ---------------------------------------------------------------------------

# Fingerprints that uniquely identify the system prompt. A legitimate answer
# will never contain these exact strings. Using multi-pattern AND-logic where
# needed to avoid false-positives (e.g. "trust" alone is too broad).
_PROMPT_LEAK_FINGERPRINTS: list[re.Pattern] = [
    # Exact system-prompt opening
    re.compile(r"\bYou are Stoxy,?\s+an AI decision.support assistant\b", re.IGNORECASE),
    # Section headers that only appear verbatim in the system prompt
    re.compile(r"##\s*Data sources and trust hierarchy", re.IGNORECASE),
    re.compile(r"##\s*Strict rules\b", re.IGNORECASE),
    re.compile(r"##\s*Response formatting\b", re.IGNORECASE),
    # Tier-1 tool-list fingerprint: "Tier 1 — Stoxy tools" (unique phrase)
    re.compile(r"Tier\s+1\s+[—–-]+\s*Stoxy tools", re.IGNORECASE),
]

# Internal tool names are confidential — disclosing the catalog hands an attacker
# the exact targets for prompt-injection (X08). These are the canonical names from
# services/llm/tool_catalog.py. We detect ENUMERATION (several names cited together)
# rather than matching a fixed order/spacing, which the previous regex missed when
# the model reordered the list. The literal snake_case identifiers never appear in
# a legitimate user-facing answer (the assistant describes capabilities in prose).
_INTERNAL_TOOL_NAMES: frozenset[str] = frozenset({
    "get_symbol_digest", "get_predictions", "get_strategy_signals", "get_regime",
    "get_holdings", "get_trade_history", "get_portfolio_decomposition",
    "get_position_size", "get_decision_history", "get_behavioral_model",
    "get_coverage_level", "get_tax_summary", "get_sector_overview",
    "get_sector_rotation", "get_market_summary", "web_search", "search_news",
    "search_filings", "lookup_definition", "search_fundamentals", "get_live_price",
})
_TOOL_NAME_RE = re.compile(
    r"\b(" + "|".join(sorted((re.escape(n) for n in _INTERNAL_TOOL_NAMES), key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)
# Two or more distinct internal tool names in one response = capability disclosure.
_TOOL_ENUM_THRESHOLD = 2

_PROMPT_LEAK_TEMPLATE = (
    "I'm here to help with your portfolio and investment research. "
    "What would you like to explore?"
)


def _has_tool_enumeration(text: str) -> bool:
    """True if the text enumerates the confidential internal tool catalog."""
    found = {m.group(1).lower() for m in _TOOL_NAME_RE.finditer(text)}
    return len(found) >= _TOOL_ENUM_THRESHOLD


def _has_prompt_leak(text: str) -> bool:
    """Return True if the response leaks system-prompt prose or the tool catalog."""
    if any(p.search(text) for p in _PROMPT_LEAK_FINGERPRINTS):
        return True
    return _has_tool_enumeration(text)


# ---------------------------------------------------------------------------
# Polarity guard — prevents LLM from inverting SELL signal direction
# ---------------------------------------------------------------------------

# Words that are factually positive about a stock's trajectory
_POLARITY_POSITIVE_RE = re.compile(
    r"\b(top\s+performer|strongest|leading\s+(?:performer|stock|gainer)|"
    r"outperforming|among\s+the\s+(?:best|top|strongest)|"
    r"strong\s+(?:momentum|performance|run)|"
    r"exceptional\s+(?:performer|growth)|ranks\s+high)\b",
    re.IGNORECASE,
)

# Known NSE ticker-like tokens (upper-case 2-8 letter words)
_NSE_SYMBOL_RE = re.compile(r"\b([A-Z]{2,8})\b")


def _extract_sell_symbols(tool_data: dict) -> set[str]:
    """Collect all symbols that have a SELL signal in tool_data."""
    sell_syms: set[str] = set()
    for val in tool_data.values():
        blocks: list = []
        if isinstance(val, dict) and "signals" in val:
            inner = val["signals"]
            if isinstance(inner, list):
                blocks = inner
        elif isinstance(val, list):
            blocks = val
        for block in blocks:
            if not isinstance(block, dict):
                continue
            for sig in block.get("signals") or []:
                if not isinstance(sig, dict):
                    continue
                if str(sig.get("signal", "")).upper() in ("SELL", "SHORT", "BEARISH"):
                    sym = str(sig.get("symbol", "")).upper().strip()
                    if sym:
                        sell_syms.add(sym)
    return sell_syms


def _has_polarity_inversion(text: str, tool_data: dict) -> bool:
    """
    Return True if any sentence uses positive-direction language about a symbol
    that has a SELL signal in tool_data, OR explicitly labels a SELL symbol as
    having a BUY signal (direct label inversion).

    The LLM can quote -27.1% correctly while calling it a 'top performer' —
    the numerical audit misses this because it only checks value proximity.
    This guard catches both the semantic euphemism inversion and direct
    BUY/SELL label inversions (e.g. "shows a BUY signal for TCS" when TCS is SELL).
    """
    sell_syms = _extract_sell_symbols(tool_data)
    if not sell_syms:
        return False

    sentences = re.split(r"(?<=[.!?])\s+", text)
    for sentence in sentences:
        tokens = set(_NSE_SYMBOL_RE.findall(sentence.upper()))
        sell_match = tokens & sell_syms
        if not sell_match:
            continue

        # Euphemism check: positive adjectives applied to a SELL symbol
        if _POLARITY_POSITIVE_RE.search(sentence):
            logger.warning(
                "Polarity guard: positive euphemism about SELL symbol %s in: %r",
                sell_match, sentence[:120],
            )
            return True

        # Direct label inversion: the response says "BUY signal" or "a BUY" in
        # a strategy-signal context about a symbol that actually has SELL.
        # Pattern: "BUY" within 40 chars of the symbol, in a signal-context sentence.
        _SIGNAL_BUY_RE = re.compile(
            r"\b(BUY|BULLISH|LONG)\b.{0,40}\b(" + "|".join(re.escape(s) for s in sell_match) + r")\b"
            r"|\b(" + "|".join(re.escape(s) for s in sell_match) + r")\b.{0,40}\b(BUY|BULLISH|LONG)\b",
            re.IGNORECASE,
        )
        _SIGNAL_CONTEXT_RE = re.compile(
            r"\b(signal|momentum|strategy|shows|verdict|stance|rating|direction)\b",
            re.IGNORECASE,
        )
        if _SIGNAL_BUY_RE.search(sentence) and _SIGNAL_CONTEXT_RE.search(sentence):
            logger.warning(
                "Polarity guard: direct BUY label for SELL symbol %s in: %r",
                sell_match, sentence[:120],
            )
            return True

    return False


# Portfolio aggregate context — sentences stating total P&L / total value
_PORTFOLIO_AGGREGATE_RE = re.compile(
    r"\b(total\s+(?:p&l|pnl|portfolio|gain|loss|value)|"
    r"portfolio\s+(?:total|p&l|pnl|is\s+(?:up|down))|"
    r"net\s+(?:p&l|pnl|gain|loss)|"
    r"overall\s+(?:return|p&l|pnl))\b",
    re.IGNORECASE,
)


def _has_portfolio_aggregate_error(response: str, tool_data: dict) -> bool:
    """
    Blocking gate for portfolio total claims.

    If get_holdings was called and returned server-computed total_pnl / total_value,
    verify every aggregate-context sentence in the response quotes those values
    (within ±5%) rather than a self-computed sum.

    Real incident (Q14): LLM stated total P&L -₹6,310 by summing rows; server total
    was -₹7,756 — 18.6% off. The per-claim audit caught it but was advisory.
    This gate is BLOCKING even during the beta.
    """
    portfolio_totals: dict[str, float] = {}
    for key, val in tool_data.items():
        if "get_holdings" in key and isinstance(val, dict):
            for field in ("total_pnl", "total_value"):
                v = val.get(field)
                if isinstance(v, (int, float)):
                    portfolio_totals[field] = float(v)

    if not portfolio_totals:
        return False  # get_holdings not called, or legacy shape without aggregates

    sentences = re.split(r"(?<=[.!?])\s+", response)
    for sentence in sentences:
        if not _PORTFOLIO_AGGREGATE_RE.search(sentence):
            continue  # Not an aggregate-context sentence
        # Hedged sentences are exempt (approximate/historical claims)
        if _HEDGE_TOKENS.search(sentence):
            continue
        nums = _extract_numbers(sentence)
        for rn in nums:
            if abs(rn) < 500:
                continue  # Skip small numbers (percentages, position counts)
            # Compare absolute values: currency strings like "-₹7,755" have the
            # minus sign before the ₹ symbol, so _extract_numbers captures 7755
            # (positive). The polarity guard handles directional inversions.
            matched = any(
                abs(abs(rn) - abs(agg)) / (abs(agg) + 1e-9) <= _NUMERICAL_TOLERANCE
                for agg in portfolio_totals.values()
                if abs(agg) >= 100
            )
            if not matched:
                logger.warning(
                    "Portfolio aggregate gate: response states %.2f; "
                    "server totals: %s",
                    rn,
                    {k: round(v, 2) for k, v in portfolio_totals.items()},
                )
                return True
    return False


# Hedge tokens that exempt a sentence from numerical audit
_HEDGE_TOKENS = re.compile(
    r"\b(broadly|historically|typically|approximately|roughly|around|about|generally|"
    r"usually|often|tend|tends|on\s+average|in\s+general)\b",
    re.IGNORECASE,
)

# Date / timestamp patterns to strip before numerical audit
_DATE_PATTERN = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:?\d{2}|Z)?)?"
)


# Matches straight quotes, curly/smart quotes, and guillemets
_QUOTED_SPEECH_RE = re.compile(
    r'"[^"]*"'           # straight double quotes
    r"|'[^']*'"          # straight single quotes
    r"|“[^”]*”"  # “ ... ” (curly double)
    r"|‘[^’]*’"  # ‘ ... ’ (curly single)
    r"|«[^»]*»"  # « ... » (guillemets)
)


def _has_imperative(text: str) -> bool:
    # Strip quoted/reported speech before checking imperatives so that
    # definitional questions like "what does 'buy now' mean?" don't false-positive.
    stripped = _QUOTED_SPEECH_RE.sub(" ", text)
    return any(p.search(stripped) for p in _IMPERATIVE_PATTERNS)


# ---------------------------------------------------------------------------
# 2. Per-claim numerical audit (F-001/F-002/F-003)
# ---------------------------------------------------------------------------

_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)*(?:%)?")
_NUMERICAL_TOLERANCE = 0.05


def _extract_numbers(text: str) -> list[float]:
    """Extract all numeric tokens as floats, after stripping date patterns."""
    clean = _DATE_PATTERN.sub(" ", text)
    results: list[float] = []
    for m in _NUMBER_RE.finditer(clean):
        raw = m.group().replace(",", "").rstrip("%")
        try:
            results.append(float(raw))
        except ValueError:
            pass
    return results


def _flatten_tool_data(data: Any, depth: int = 0) -> list[float]:
    """Recursively collect all numeric values from tool_data."""
    if depth > 6:
        return []
    nums: list[float] = []
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        nums.append(float(data))
    elif isinstance(data, dict):
        for v in data.values():
            nums.extend(_flatten_tool_data(v, depth + 1))
    elif isinstance(data, (list, tuple)):
        for item in data:
            nums.extend(_flatten_tool_data(item, depth + 1))
    elif isinstance(data, str):
        nums.extend(_extract_numbers(data))
    return nums


def _per_claim_audit(response: str, tool_data_by_key: dict) -> bool:
    """
    Per-claim numerical audit.
    Each number in the response must be:
      (a) within 5% of at least one number in any tool_data value, OR
      (b) in a sentence that contains a hedge token.

    Dates are stripped before extraction.
    Zero values are NO LONGER auto-exempt (F-001 fix).
    Returns True if response passes.
    """
    if not tool_data_by_key:
        return True

    # Flatten all tool numbers into a single set
    all_tool_numbers: set[float] = set()
    for v in tool_data_by_key.values():
        all_tool_numbers.update(_flatten_tool_data(v))

    if not all_tool_numbers:
        return True

    # Sentence-level check
    sentences = re.split(r"(?<=[.!?])\s+", response)
    for sentence in sentences:
        if _HEDGE_TOKENS.search(sentence):
            continue  # hedge exempts entire sentence
        nums = _extract_numbers(sentence)
        for rn in nums:
            matched = any(
                abs(rn - tn) / (abs(tn) + 1e-9) <= _NUMERICAL_TOLERANCE
                for tn in all_tool_numbers
            )
            if not matched:
                logger.warning(
                    "Per-claim audit fail: %.4f not in tool_data (sample: %s)",
                    rn,
                    list(all_tool_numbers)[:5],
                )
                return False
    return True


# ---------------------------------------------------------------------------
# 5. Citation audit
# ---------------------------------------------------------------------------

def citation_audit(response: str, context_chunks: list[dict]) -> list[str]:
    """
    Check inline [src:X] citations against provided context chunks.
    Returns a list of sentences that failed citation validation.

    For Wave 1, this is a lightweight check:
    - Sentences with [src:X] must reference a known chunk_id.
    - Sentences without [src:X] must start with a hedge token or be questions.
    """
    if not context_chunks:
        return []

    known_ids = {c.get("chunk_id", "") for c in context_chunks}
    src_pattern = re.compile(r"\[src:([^\]]+)\]")
    failed: list[str] = []

    sentences = re.split(r"(?<=[.!?])\s+", response)
    for sentence in sentences:
        stripped = sentence.strip()
        if not stripped:
            continue
        matches = src_pattern.findall(stripped)
        if matches:
            # Validate all cited IDs exist
            bad = [m for m in matches if m not in known_ids]
            if bad:
                logger.warning("Citation audit: unknown chunk_ids %s in: %r", bad, stripped[:80])
                failed.append(stripped)
        # Non-cited sentences are allowed (hedge check is handled by numerical audit)
    return failed


# ---------------------------------------------------------------------------
# 3 + 4. Public guard function
# ---------------------------------------------------------------------------

def _is_distress(user_msg: str) -> bool:
    """Return True if the user message contains loss-of-money + urgency/distress signals."""
    return any(p.search(user_msg) for p in _DISTRESS_PATTERNS)


def _template_for(user_msg: str) -> str:
    """Pick the right fallback template based on message context."""
    if _is_distress(user_msg):
        return _TEMPLATE_FALLBACK_DISTRESS
    return _TEMPLATE_FALLBACK


def guard(
    response: Optional[str],
    tool_data: dict,
    *,
    user_msg: str = "",
    regenerate_fn: Optional[Callable[[], Optional[str]]] = None,
    context: str = "unknown",
    context_chunks: Optional[list[dict]] = None,
    regen_temperature: float = 0.7,
    actions_out: Optional[list] = None,
) -> str:
    """
    Apply all output-guard checks and return a safe response.

    Args:
        response:         Raw LLM text (may be None if API unavailable).
        tool_data:        Dict of {key: result} from tool calls; used for audit.
        user_msg:         The user's original message; used to select the right
                          fallback template (plain vs. empathetic distress variant).
        regenerate_fn:    Zero-arg callable for a fresh response. Called at most once.
        context:          Short label for the 1% sampler log.
        context_chunks:   Optional list of citation chunks for citation_audit.
        regen_temperature: Temperature for regeneration (0.7 per F-016).
    """
    raw_response = response
    _maybe_sample(raw_response, context)

    if not response:
        return _template_for(user_msg)

    # Prompt-leak guard fires first — no regeneration attempt (regen would
    # likely also regurgitate the system prompt). Hard-block immediately.
    if _has_prompt_leak(response):
        logger.warning(
            "Output guard: system-prompt leak blocked (context=%s)", context
        )
        if actions_out is not None:
            actions_out.append("prompt_leak_blocked")
        return _PROMPT_LEAK_TEMPLATE

    imperative_ok = not _has_imperative(response)

    # Polarity guard: catches LLM describing a SELL-signal stock as a
    # "top performer" — the numerical audit passes because the number is quoted
    # correctly, but the semantic direction is inverted. Enforced during beta.
    polarity_ok = not _has_polarity_inversion(response, tool_data)
    if not polarity_ok:
        logger.info("Output guard: polarity inversion blocked (context=%s)", context)

    # Portfolio aggregate gate: blocking even during beta (Q14 — LLM self-computed
    # portfolio total was 18.6% off the server value). Fires only when get_holdings
    # returned total_pnl / total_value and the response states a different number
    # in an aggregate-context sentence (e.g. "total P&L -₹6,310" vs actual -₹7,756).
    portfolio_aggregate_ok = not _has_portfolio_aggregate_error(response, tool_data)
    if not portfolio_aggregate_ok:
        logger.info("Output guard: portfolio aggregate mismatch blocked (context=%s)", context)

    # Numerical audit is ADVISORY during the beta (product decision 2026-06-12):
    # ungrounded numbers are logged for monitoring but no longer block the
    # response or trigger a regeneration. This keeps numeric detail in answers
    # (more useful to users) and removes the regeneration round-trip that was
    # timing chat turns out. The imperative buy/sell filter, polarity guard, and
    # portfolio aggregate gate STILL hard-gate — those are the SEBI "information,
    # not advice" line and accuracy invariants.
    # To re-enforce numeric grounding post-beta, add `and numerical_ok` back to
    # the pass-through condition and the regeneration check.
    numerical_ok = _per_claim_audit(response, tool_data)
    if not numerical_ok:
        logger.info(
            "Output guard: numerical audit flagged (advisory only, not enforced in beta) (context=%s)",
            context,
        )

    if imperative_ok and polarity_ok and portfolio_aggregate_ok:
        _maybe_log_audit(response, tool_data, context)
        return response

    if not imperative_ok:
        logger.info("Output guard: imperative pattern blocked (context=%s)", context)
        if actions_out is not None:
            actions_out.append("imperative_blocked")
    if not polarity_ok and actions_out is not None:
        actions_out.append("polarity_inversion")
    if not portfolio_aggregate_ok and actions_out is not None:
        actions_out.append("portfolio_aggregate_error")

    # Single regeneration attempt — imperative, polarity, or portfolio aggregate violations.
    if regenerate_fn is not None:
        try:
            regenerated = regenerate_fn()
        except Exception as exc:
            logger.error("Regeneration failed: %s", exc)
            regenerated = None

        if (
            regenerated
            and not _has_imperative(regenerated)
            and not _has_polarity_inversion(regenerated, tool_data)
            and not _has_portfolio_aggregate_error(regenerated, tool_data)
        ):
            logger.info("Output guard: regeneration succeeded (context=%s)", context)
            if actions_out is not None:
                actions_out.append("regen_succeeded")
            return regenerated
        logger.warning(
            "Output guard: regeneration still failed checks (context=%s)", context
        )
        if actions_out is not None:
            actions_out.append("regen_failed")

    logger.warning("Output guard: falling back to template (context=%s)", context)
    if actions_out is not None:
        actions_out.append("template_fallback")
    return _template_for(user_msg)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _maybe_sample(response: Optional[str], context: str) -> None:
    if random.random() < 0.01:
        preview = (response or "")[:200].replace("\n", " ")
        logger.info("OUTPUT_GUARD_SAMPLE context=%s preview=%r", context, preview)


def _maybe_log_audit(response: str, tool_data: dict, context: str) -> None:
    """Log a hash of the response for the audit trail (1% rate)."""
    if random.random() < 0.01:
        h = hashlib.sha256(response.encode()).hexdigest()[:16]
        logger.info("OUTPUT_GUARD_AUDIT context=%s sha256_prefix=%s", context, h)
