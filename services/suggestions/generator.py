"""Fresh 'Try Asking' home suggestions — deterministic, grounded in latest news.

Templates neutral, non-advisory investor questions from the most recent market
news (the `news_items` store), so the public home reflects today's big stories
with zero LLM cost and no advice. Cached per day; falls back to an evergreen
pool when news is empty or unavailable.

Returns: list of {"text": str, "tag": str}.
"""
from __future__ import annotations

import copy
import datetime
import json
import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger("stoxy.suggestions")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = str(_REPO_ROOT / "storage" / "stoxy.db")

_LOOKBACK_DAYS = 5
_CACHE: dict[tuple[str, int], list[dict]] = {}

# Evergreen fallback — always sensible, never time-sensitive, SEBI-safe (informational).
_FALLBACK: list[dict] = [
    {"text": "Why did INFY drop 8% today?", "tag": "Live data"},
    {"text": "Compare TCS vs Infosys valuation", "tag": "Compare"},
    {"text": "Which NIFTY 50 stocks have insider buying?", "tag": "Signals"},
    {"text": "RELIANCE ka PE ratio kya hai?", "tag": "Fundamentals"},
    {"text": "What does EV/EBITDA mean?", "tag": "Learn"},
    {"text": "How concentrated is the NIFTY in its top 5 stocks?", "tag": "Markets"},
    {"text": "Is HDFC Bank being acquired?", "tag": "News"},
    {"text": "ITC demerger ka mujhpe kya impact hoga?", "tag": "Learn"},
]

# Neutral, non-advisory question templates keyed off news. {t} = ticker.
_TICKER_TEMPLATES = [
    "Why is {t} in the news today?",
    "What's the latest on {t}?",
    "What's driving {t} today?",
    "What happened with {t} recently?",
]
_EVENT_TEMPLATES = {
    "earnings": "What did {t}'s latest results show?",
    "results": "What did {t}'s latest results show?",
    "merger": "What's the {t} deal about?",
    "acquisition": "What's the {t} acquisition about?",
    "order": "What's behind {t}'s latest order win?",
    "management": "What's the leadership change at {t}?",
}


def _parse_tickers(raw: str | None) -> list[str]:
    try:
        return [str(x).upper() for x in json.loads(raw or "[]")]
    except Exception:
        return []


def _fetch_recent_news() -> list[dict]:
    since = (datetime.date.today() - datetime.timedelta(days=_LOOKBACK_DAYS)).isoformat()
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT title, published_at, tickers, event_type "
            "FROM news_items "
            "WHERE safety_class IN ('clean','suspicious') AND published_at >= ? "
            "ORDER BY published_at DESC LIMIT 80",
            (since,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def _build_from_news(limit: int) -> list[dict]:
    news = _fetch_recent_news()
    suggestions: list[dict] = []
    seen: set[str] = set()
    ti = 0
    for r in news:
        tickers = _parse_tickers(r.get("tickers"))
        if not tickers:
            continue
        t = tickers[0]
        if not t or t in seen:
            continue
        seen.add(t)
        event = (r.get("event_type") or "").lower()
        if event in _EVENT_TEMPLATES:
            text = _EVENT_TEMPLATES[event].format(t=t)
            tag = "Results" if event in ("earnings", "results") else event.title()
        else:
            text = _TICKER_TEMPLATES[ti % len(_TICKER_TEMPLATES)].format(t=t)
            tag = "News"
            ti += 1
        suggestions.append({"text": text, "tag": tag})
        if len(suggestions) >= limit:
            break
    return suggestions


def get_home_suggestions(limit: int = 6) -> list[dict]:
    """Return up to `limit` fresh suggestions, grounded in recent news.

    Cached per (day, limit). Only news-derived results are cached, so a day that
    starts with an empty news store retries until the pipeline populates it.
    """
    key = (datetime.date.today().isoformat(), limit)
    if key in _CACHE:
        return copy.deepcopy(_CACHE[key])

    try:
        from_news = _build_from_news(limit)
    except Exception as exc:
        logger.warning("get_home_suggestions: news source unavailable: %s", exc)
        from_news = []

    result = list(from_news)
    if len(result) < limit:
        have = {s["text"] for s in result}
        for f in _FALLBACK:
            if f["text"] not in have:
                result.append(f)
                have.add(f["text"])
            if len(result) >= limit:
                break

    result = result[:limit]
    if from_news:  # cache only real news-derived feeds
        _CACHE[key] = copy.deepcopy(result)
    return result
