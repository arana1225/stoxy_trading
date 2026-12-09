"""
Intent Router — P1.8.8
-----------------------
Haiku 4.5 intent classifier for incoming chat messages.
Determines which Tier-2 retrieval paths to activate.

Intent categories:
  - news_query:       user asks about recent news, announcements, market events
  - filing_query:     user asks about corporate filings, earnings, dividends, AGMs
  - definition_query: user asks what a term means (P/E ratio, EBITDA, PCR, etc.)
  - portfolio_query:  user asks about their own holdings/portfolio
  - general:          none of the above — direct LLM answer

Public API
----------
    classify_intent(user_msg: str) -> IntentResult
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger("stoxy.retrieval.router")

# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass
class IntentResult:
    intent: str              # news_query | filing_query | definition_query | portfolio_query | general
    confidence: float        # 0.0–1.0
    tickers: list[str]       # NSE symbols found in query (empty list if none)
    search_query: str        # cleaned search string for FTS


# ---------------------------------------------------------------------------
# Regex pre-classifier (fast path, no LLM cost)
# ---------------------------------------------------------------------------

_NEWS_TRIGGERS = re.compile(
    r"\b(news|latest|recent|update|today|yesterday|announcement|market wrap|"
    r"sensex|nifty\s+(?:today|performance)|rbi|budget|announcement|rally|"
    r"fall|crash|record|ipo|listing)\b",
    re.IGNORECASE,
)

_FILING_TRIGGERS = re.compile(
    r"\b(earn(?:ings|ed)|result[s]?|profit|revenue|dividend|bonus|split|"
    r"agm|egm|board\s+meeting|q[1-4]\s*fy|quarterly|annual\s+report|"
    r"filing|disclosure|insider|shareholding)\b",
    re.IGNORECASE,
)

_DEFINITION_TRIGGERS = re.compile(
    r"\b(what\s+is|what\s+are|what\s+does|mean|meaning|define|explain|"
    r"pe\s*ratio|p\/e|ebitda|eps|roe|roce|pcr|oi\b|open\s+interest|"
    r"circuit|upper\s+circuit|lower\s+circuit|fut(?:ure)?|option[s]?\s+chain|"
    r"beta|alpha|sharpe|drawdown|atr|rsi|macd|"
    # Tax-fact terms — route to the (seeded, current) definitions store so the
    # answer comes from verified India tax facts, not stale training memory (T1/T2).
    r"buyback|wash\s*sale|tax.?loss|harvest(?:ing)?|ltcg|stcg|grandfather)\b",
    re.IGNORECASE,
)

_FUNDAMENTALS_TRIGGERS = re.compile(
    r"\b(fundamental[s]?|pe\s+ratio|p\/e\s+ratio|revenue|earnings\s+per\s+share|"
    r"eps\b|roe\b|roce\b|debt.to.equity|market\s+cap|profit|net\s+income|"
    r"ebitda|free\s+cash\s+flow|dividend\s+yield|book\s+value|quarterly\s+result[s]?|"
    r"annual\s+result[s]?|balance\s+sheet|valuation|52.week|price.to.book|pb\s+ratio|"
    r"show\s+me\s+(?:the\s+)?(?:fundamentals?|financials?|numbers?))\b",
    re.IGNORECASE,
)

_PORTFOLIO_TRIGGERS = re.compile(
    r"\b(my\s+(?:portfolio|holding[s]?|position[s]?)|"
    r"i\s+(?:hold|own|bought|have)|mera|mere|apna)\b",
    re.IGNORECASE,
)

# NSE known tickers pattern (top 80 by market cap)
_KNOWN_TICKERS = {
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK",
    "KOTAKBANK", "BAJFINANCE", "LT", "WIPRO", "HCLTECH", "TECHM", "ITC",
    "HINDUNILVR", "ASIANPAINT", "MARUTI", "TATAMOTORS", "TATASTEEL", "ADANIENT",
    "ADANIPORTS", "ADANIGREEN", "APOLLOHOSP", "SUNPHARMA", "DRREDDY", "CIPLA",
    "DIVISLAB", "NTPC", "POWERGRID", "ONGC", "COALINDIA", "BPCL", "TITAN",
    "ULTRACEMCO", "NESTLEIND", "BRITANNIA", "DMART", "ZOMATO", "NYKAA",
    "PAYTM", "IRCTC", "BAJAJFINSV", "HEROMOTOCO", "EICHERMOT", "GRASIM",
    "JSWSTEEL", "HINDALCO", "VEDL", "INDUSINDBK", "UPL", "TATACONSUM",
    "HDFC", "BAJAJ-AUTO", "BHARTIARTL", "PIDILITIND", "SRF", "HAVELLS",
    "MUTHOOTFIN", "CHOLAFIN", "BERGEPAINT", "DABUR", "MARICO", "COLPAL",
    "GODREJCP", "TATAPOWER", "TORNTPOWER", "CESC", "NHPC", "SJVN",
    "RECLTD", "PFC", "IRFC", "HFCL", "MTNL", "BSNL",
    "SUZLON", "ADANIENSOL", "TRENT", "DELHIVERY", "NAUKRI", "POLICYBZR",
}

_TICKER_RE = re.compile(
    r"\b(" + "|".join(sorted(_KNOWN_TICKERS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def _extract_tickers(text: str) -> list[str]:
    # Symbol tokens in the text (RELIANCE, INFY, …).
    out = list(dict.fromkeys(_TICKER_RE.findall(text.upper())))
    # Plus company NAMES resolved via the shared alias map ("Infosys"→INFY,
    # "Bharti Airtel"→BHARTIARTL). Without this, name-bodied news/concall queries
    # yield no ticker and the entire ticker-aware retrieval + web fallback is skipped.
    try:
        from services.news_pipeline.ticker_tagger import tag as _tag
        for t in _tag(text, ""):
            if t not in out:
                out.append(t)
    except Exception:
        pass
    return out


def _clean_search_query(text: str) -> str:
    """Strip stop-words and keep content tokens for FTS."""
    stop = {"what", "is", "are", "does", "the", "a", "an", "of", "in", "on",
            "at", "to", "for", "with", "and", "or", "do", "i", "my", "me",
            "can", "tell", "about", "latest", "recent", "today", "please"}
    tokens = re.findall(r"\b\w+\b", text.lower())
    kept = [t for t in tokens if t not in stop and len(t) > 2]
    return " ".join(kept) if kept else text[:80]


def _regex_classify(user_msg: str) -> IntentResult | None:
    """Fast regex path. Returns None if ambiguous (fall through to LLM)."""
    tickers = _extract_tickers(user_msg)
    sq = _clean_search_query(user_msg)

    if _PORTFOLIO_TRIGGERS.search(user_msg):
        return IntentResult("portfolio_query", 0.85, tickers, sq)
    # fundamentals before filing: "TCS revenue P/E" is a fundamentals lookup,
    # not a filing event — but only when a ticker is present to scope it
    if _FUNDAMENTALS_TRIGGERS.search(user_msg) and tickers:
        return IntentResult("fundamentals_query", 0.80, tickers, sq)
    if _FILING_TRIGGERS.search(user_msg):
        return IntentResult("filing_query", 0.80, tickers, sq)
    if _NEWS_TRIGGERS.search(user_msg):
        return IntentResult("news_query", 0.75, tickers, sq)
    # Definition check last — "what is/are" is broad and should only win
    # when nothing more specific matched above
    if _DEFINITION_TRIGGERS.search(user_msg):
        return IntentResult("definition_query", 0.75, tickers, sq)
    return None


# ---------------------------------------------------------------------------
# LLM classifier (Haiku 4.5)
# ---------------------------------------------------------------------------

_INTENT_PROMPT = """You are a query intent classifier for an Indian stock market assistant.

Classify the user's message into ONE intent:
- news_query: asks about recent market news, announcements, price moves, RBI/SEBI decisions
- filing_query: asks about corporate filings, earnings, dividends, quarterly results, AGMs
- definition_query: asks what a financial term means (P/E, EBITDA, PCR, circuit, etc.)
- portfolio_query: asks about their own holdings, positions, or portfolio
- fundamentals_query: asks about a stock's fundamental data — revenue, P/E, ROE, earnings, market cap, balance sheet
- general: none of the above (general market question, strategy, calculation, etc.)

Also extract any NSE ticker symbols mentioned (e.g., RELIANCE, INFY, HDFCBANK).

Return JSON only: {{"intent": "<one of 6>", "confidence": 0.0-1.0, "tickers": ["SYMBOL", ...]}}

User message: {user_msg}"""


def _llm_classify(user_msg: str) -> IntentResult | None:
    try:
        import json
        from services.llm.claude_provider import complete

        raw = complete(
            _INTENT_PROMPT.format(user_msg=user_msg[:300]),
            model="claude-haiku-4-5-20251001",
            max_tokens=80,
            temperature=0.0,
        )
        if not raw:
            return None

        raw = re.sub(r"```(?:json)?", "", raw).strip().strip("`")
        parsed = json.loads(raw)

        intent = parsed.get("intent", "general")
        valid_intents = {"news_query", "filing_query", "definition_query",
                         "portfolio_query", "fundamentals_query", "general"}
        if intent not in valid_intents:
            intent = "general"

        return IntentResult(
            intent=intent,
            confidence=float(parsed.get("confidence", 0.7)),
            tickers=[t.upper() for t in parsed.get("tickers", [])],
            search_query=_clean_search_query(user_msg),
        )
    except Exception as exc:
        logger.debug("Intent LLM classify failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def classify_intent(user_msg: str) -> IntentResult:
    """
    Classify the user message intent for Tier-2 retrieval routing.

    Fast path: regex patterns (no LLM call).
    Slow path: Haiku 4.5 classifier if regex is ambiguous.
    Fallback: IntentResult("general", ...) if LLM unavailable.
    """
    result = _regex_classify(user_msg)
    if result is not None:
        return result

    result = _llm_classify(user_msg)
    if result is not None:
        return result

    return IntentResult(
        intent="general",
        confidence=0.5,
        tickers=_extract_tickers(user_msg),
        search_query=_clean_search_query(user_msg),
    )
