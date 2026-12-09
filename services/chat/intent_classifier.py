"""Phase 3 — Chat Intent Classifier.

Extends the existing Tier-2 intent router (services/retrieval/router.py) with
the freshness × scope dimensions needed by the §3.8 routing rule.

Every query is classified on two axes:
  freshness: "FRESH" | "ANALYTICAL"
  scope:     "stock" | "portfolio" | "cross_sectional" | "educational"

Routing rule (§3.8):
  - FRESH  → live-fetch arm triggered (stubbed in Phase 3, activated in Phase 6)
  - ANALYTICAL + stock/portfolio → fast path (signal store + doc store)
  - educational/definition → direct LLM (no retrieval cost)

FRESH triggers (bias toward fetching — §3.8 error asymmetry):
  - Explicit recency words: today, abhi, this morning, just now, latest, breaking
  - Price-action words on a specific stock: down, crash, rally, spike, halted
  - "Why is X [moving/falling/rising]" constructions
  - Hinglish freshness: abhi, aaj, kal, filhaal

ANALYTICAL triggers (everything else that doesn't match FRESH):
  - Valuation, quality, fundamentals, comparison questions
  - "Is X overvalued?", "How does X score on Y?", "Tell me about X"
  - Educational definitions

Public API
----------
    classify_chat_intent(user_msg: str) -> ChatIntent
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger("stoxy.chat.intent_classifier")

# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass
class ChatIntent:
    """Classification result for a chat query."""
    freshness: str          # "FRESH" | "ANALYTICAL"
    scope: str              # "stock" | "portfolio" | "cross_sectional" | "educational"
    tickers: list[str]      # NSE symbols extracted from query
    query: str              # original query (preserved for compose)
    confidence: float = 0.8
    routing_reason: str = ""


# ---------------------------------------------------------------------------
# Regex patterns — FRESH triggers
# ---------------------------------------------------------------------------

_FRESH_TIME_TRIGGERS = re.compile(
    r"\b(today|this\s+morning|this\s+afternoon|this\s+evening|just\s+now|"
    r"right\s+now|abhi|aaj|filhaal|kal\s+(?:se|tak)|breaking|"
    r"minutes?\s+ago|hours?\s+ago|currently|current\s+(?:price|rate|level|status)|"
    r"at\s+(?:the\s+)?moment|"
    r"(?:latest|recent|new)\s+(?:news|update|announcement|filing|result|order|"
    r"circular|notification|disclosure))\b",
    re.IGNORECASE,
)

_FRESH_WHY_TRIGGERS = re.compile(
    r"\b(?:why\s+is|why\s+did|what\s+happened\s+to|what\s+(?:caused|made))\b"
    r".{0,40}"
    r"\b(down|up|fall(?:ing|en)?|drop(?:ping)?|crash(?:ing)?|rally(?:ing)?|"
    r"spike|halt(?:ed)?|circuit|surge|jump(?:ed)?)\b",
    re.IGNORECASE,
)

_FRESH_PRICE_STATE = re.compile(
    r"\b(crash(?:ing|ed)?|circuit\s+(?:breaker|halt)|halted|suspended|"
    r"upper\s+circuit|lower\s+circuit)\b",
    re.IGNORECASE,
)

_FRESH_EXPLICIT = re.compile(
    r"\b(latest\s+on|what'?s\s+(?:new|happening|going\s+on)|"
    r"any\s+(?:news|update|announcement)|kya\s+ho\s+raha|kya\s+chal\s+raha|"
    r"news\s+(?:pe|mein|about))\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Scope patterns
# ---------------------------------------------------------------------------

_PORTFOLIO_SCOPE = re.compile(
    r"\b(my\s+(?:portfolio|holding[s]?|position[s]?|stock[s]?)|"
    r"i\s+(?:hold|own|bought|have|invested)|mera|mere\s+|apna|"
    r"portfolio\s+(?:mein|ka|ki))\b",
    re.IGNORECASE,
)

_EDUCATIONAL_SCOPE = re.compile(
    r"\b(what\s+(?:is|are|does\s+\w+\s+mean)|define|explain\s+(?:what|the)|"
    r"meaning\s+of|how\s+(?:does|do)\s+.{0,30}(?:work|calculated|compute))\b",
    re.IGNORECASE,
)

_CROSS_SECTIONAL = re.compile(
    r"\b(which\s+(?:stock|sector|company)|all\s+(?:stock|sector)|"
    r"top\s+\d+|best\s+(?:stock|sector)|compare\s+(?:sector|index|all))\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Ticker extraction — reuses the existing router's known-ticker set
# ---------------------------------------------------------------------------

def _get_ticker_re() -> re.Pattern:
    try:
        from services.retrieval.router import _KNOWN_TICKERS, _TICKER_RE
        return _TICKER_RE
    except Exception:
        return re.compile(r"\b([A-Z]{2,12})\b")


def _extract_tickers(text: str) -> list[str]:
    ticker_re = _get_ticker_re()
    found = ticker_re.findall(text.upper())
    return list(dict.fromkeys(found))


# ---------------------------------------------------------------------------
# Public classifier
# ---------------------------------------------------------------------------

def classify_chat_intent(user_msg: str) -> ChatIntent:
    """Classify a chat query for the Phase 3 routing decision.

    Fast regex path first; falls back to existing LLM classifier if ambiguous.
    Returns ChatIntent with freshness × scope × tickers.
    """
    tickers = _extract_tickers(user_msg)

    # --- Scope detection ---
    if _PORTFOLIO_SCOPE.search(user_msg):
        scope = "portfolio"
    elif _EDUCATIONAL_SCOPE.search(user_msg):
        scope = "educational"
    elif _CROSS_SECTIONAL.search(user_msg) and not tickers:
        scope = "cross_sectional"
    elif tickers:
        scope = "stock"
    else:
        scope = "general"

    # --- Freshness detection (FRESH wins over ANALYTICAL if any trigger fires) ---
    freshness = "ANALYTICAL"
    routing_reason = "no_freshness_trigger"

    if _FRESH_TIME_TRIGGERS.search(user_msg):
        freshness = "FRESH"
        routing_reason = "time_trigger"
    elif _FRESH_WHY_TRIGGERS.search(user_msg):
        freshness = "FRESH"
        routing_reason = "why_price_action"
    elif _FRESH_PRICE_STATE.search(user_msg):
        freshness = "FRESH"
        routing_reason = "price_state_trigger"
    elif _FRESH_EXPLICIT.search(user_msg):
        freshness = "FRESH"
        routing_reason = "explicit_news_request"

    logger.debug(
        "classify_chat_intent: freshness=%s scope=%s tickers=%s reason=%s query=%r",
        freshness, scope, tickers, routing_reason, user_msg[:80],
    )

    return ChatIntent(
        freshness=freshness,
        scope=scope,
        tickers=tickers,
        query=user_msg,
        confidence=0.85 if freshness == "FRESH" else 0.80,
        routing_reason=routing_reason,
    )
