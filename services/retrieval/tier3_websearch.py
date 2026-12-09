"""
Tier-3 Tavily Web Search — P1.8.9
-----------------------------------
Pro+ only. Hard-capped at 20 searches/user/month (Wave 1 lean budget).
Falls back gracefully if TAVILY_API_KEY is absent or cap is exceeded.

Wave 1 constraints:
  - Max 20 searches per user per month (user_web_search_quota table)
  - TAVILY_API_KEY must be set in .env; absent → return WebSearchResult(available=False)
  - tavily-python package optional; absent → degraded result
  - Only Pro+ users may call this (tier gate enforced in chat.py, not here)

Public API
----------
    web_search(user_id, query, max_results) -> WebSearchResult
    get_remaining_quota(user_id) -> int
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger("stoxy.retrieval.tier3_websearch")

_MONTHLY_CAP = int(os.getenv("STOXY_WEBSEARCH_MONTHLY_CAP", "20"))  # per-user safety cap (cost guard)


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass
class WebSearchResult:
    available: bool            # False → show upgrade CTA or error
    query: str
    results: list[dict] = field(default_factory=list)
    used_this_month: int = 0
    remaining_quota: int = 0
    error: Optional[str] = None
    requires_upgrade: bool = False  # True → user is not Pro+


# ---------------------------------------------------------------------------
# Quota helpers
# ---------------------------------------------------------------------------

def _current_month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def get_remaining_quota(user_id: str) -> int:
    """Return how many searches remain for this user this month."""
    from services.db.session import db_session
    from services.db.models import UserWebSearchQuota
    month = _current_month_key()
    try:
        with db_session() as db:
            row = db.get(UserWebSearchQuota, (user_id, month))
            used = row.count_this_month if row else 0
            return max(0, _MONTHLY_CAP - used)
    except Exception as exc:
        logger.warning("get_remaining_quota(%s) failed: %s", user_id, exc)
        return 0


def _increment_quota(user_id: str) -> int:
    """Upsert quota row and return new count."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    from services.db.session import db_session, engine
    from services.db.models import UserWebSearchQuota
    month = _current_month_key()
    now = datetime.now(timezone.utc)
    with db_session() as db:
        if engine.dialect.name == "postgresql":
            stmt = (
                pg_insert(UserWebSearchQuota)
                .values(user_id=user_id, month_key=month, count_this_month=1, last_used_at=now)
                .on_conflict_do_update(
                    index_elements=["user_id", "month_key"],
                    set_={"count_this_month": UserWebSearchQuota.count_this_month + 1, "last_used_at": now},
                )
            )
        else:
            stmt = (
                sqlite_insert(UserWebSearchQuota)
                .values(user_id=user_id, month_key=month, count_this_month=1, last_used_at=now)
                .on_conflict_do_update(
                    index_elements=["user_id", "month_key"],
                    set_={"count_this_month": UserWebSearchQuota.count_this_month + 1, "last_used_at": now},
                )
            )
        db.execute(stmt)
        row = db.get(UserWebSearchQuota, (user_id, month))
        return row.count_this_month if row else 1


# ---------------------------------------------------------------------------
# Tier gate helper (called from chat.py / orchestrator)
# ---------------------------------------------------------------------------

def is_pro_plus(user_id: str) -> bool:
    """Check if a user has Pro+ tier via user_profiles feature_flags.

    During the beta period (STOXY_BETA_OPEN) every gate is open, so web search is
    available to all — otherwise this DB-based check would keep it locked even when
    every tier-based gate is upgraded to pro+.
    """
    from core.config import is_beta_open
    if is_beta_open():
        return True
    try:
        import json
        from services.db.session import db_session
        from sqlalchemy import text
        with db_session() as db:
            row = db.execute(
                text("SELECT feature_flags FROM user_profiles WHERE user_id = :uid"),
                {"uid": user_id},
            ).fetchone()
            if row and row[0]:
                flags = json.loads(row[0])
                return flags.get("tier", "free") in ("pro_plus", "admin")
    except Exception as exc:
        logger.debug("is_pro_plus(%s) check failed: %s", user_id, exc)
    return False


# ---------------------------------------------------------------------------
# Tavily search
# ---------------------------------------------------------------------------

def _do_tavily_search(query: str, max_results: int) -> list[dict]:
    """Call Tavily API. Raises ImportError if package absent, ValueError if key missing."""
    api_key = os.environ.get("TAVILY_API_KEY")
    if not api_key:
        raise ValueError("TAVILY_API_KEY not set")

    try:
        from tavily import TavilyClient  # type: ignore[import]
    except ImportError:
        raise ImportError("tavily-python not installed; add tavily-python to requirements.txt")

    client = TavilyClient(api_key=api_key)
    response = client.search(
        query=query,
        search_depth="basic",
        include_answer=False,
        include_raw_content=False,
        max_results=min(max_results, 5),
    )

    chunks = []
    for r in response.get("results", []):
        chunks.append({
            "chunk_id": f"web_{hash(r.get('url', '')):#010x}",
            "title": r.get("title", ""),
            "excerpt": (r.get("content") or r.get("snippet") or "")[:300],
            "source_url": r.get("url", ""),
            "published_at": r.get("published_date", ""),
            "score": r.get("score", 0.0),
            "_source_table": "web",
        })
    return chunks


_TRANSIENT_MARKERS = (
    "503", "502", "unavailable", "429", "resource_exhausted", "deadline",
    "timeout", "timed out",
)


# Total wall-clock budget for one grounded search (all attempts + backoff). Kept
# safely under the 60s chat UI timeout so a flaky provider degrades to "unavailable"
# instead of hanging the turn past the client deadline.
_TOTAL_BUDGET_S = float(os.getenv("STOXY_WEBSEARCH_TOTAL_BUDGET_S", "45"))
# Per-call HTTP timeout (seconds) on the grounding request itself, so a single hung
# connection can't block a worker thread indefinitely.
_CALL_TIMEOUT_S = float(os.getenv("STOXY_WEBSEARCH_CALL_TIMEOUT_S", "22"))


def _with_retries(
    fn,
    *,
    attempts: int = 3,
    sleep=time.sleep,
    total_budget_s: float = _TOTAL_BUDGET_S,
    monotonic=time.monotonic,
):
    """Run fn, retrying only TRANSIENT failures (503/429/UNAVAILABLE/…) with
    exponential backoff (2s, 4s, 8s, capped 30s). Non-transient errors raise at
    once. Mirrors the Gemini chat-completion retry so web search isn't one-shot.

    A total wall-clock deadline bounds the whole sequence: once the elapsed time
    exceeds ``total_budget_s`` we stop instead of launching another full-timeout
    attempt, so one flaky provider can never push a chat turn past the UI budget."""
    last = None
    start = monotonic()
    for attempt in range(attempts):
        if monotonic() - start >= total_budget_s:
            break
        try:
            return fn()
        except Exception as exc:
            last = exc
            if not any(m in str(exc).lower() for m in _TRANSIENT_MARKERS):
                raise
            if attempt < attempts - 1:
                sleep(min(2 ** (attempt + 1), 30))
    raise last  # type: ignore[misc]


def _gemini_grounded_search(query: str, max_results: int) -> list[dict]:
    """Web search via Gemini grounding, with transient-error retry/backoff."""
    return _with_retries(lambda: _gemini_grounded_once(query, max_results))


def _gemini_grounded_once(query: str, max_results: int) -> list[dict]:
    """Single Gemini Google-Search grounding call (reuses GEMINI_API_KEY).

    Returns a synthesized, sourced answer as the lead chunk plus the grounding
    source links — same chunk shape as the Tavily backend. Raises (caught by
    web_search → unavailable) when the key/SDK is missing or grounding is empty.
    """
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY not set")
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        raise ImportError("google-genai not installed")

    # Grounding needs a full flash model; the lite default doesn't support it well.
    model = os.getenv("GEMINI_SEARCH_MODEL", "gemini-2.5-flash")
    # Explicit HTTP timeout (ms) so a hung connection can't block the worker thread
    # indefinitely; a timeout surfaces as a transient error and is retried/deadlined.
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=int(_CALL_TIMEOUT_S * 1000)),
    )
    resp = client.models.generate_content(
        model=model,
        contents=(
            "Give the latest factual, sourced answer for this Indian stock-market "
            "query. Be concise and specific (dates, numbers, named events).\n\n"
            f"Query: {query}"
        ),
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.0,
        ),
    )

    answer = (getattr(resp, "text", "") or "").strip()
    sources: list[dict] = []
    try:
        meta = resp.candidates[0].grounding_metadata
        for gc in (getattr(meta, "grounding_chunks", None) or []):
            web = getattr(gc, "web", None)
            uri = getattr(web, "uri", None) if web else None
            if uri:
                sources.append({"title": (getattr(web, "title", "") or uri), "uri": uri})
    except Exception:
        pass

    chunks: list[dict] = []
    if answer:
        chunks.append({
            "chunk_id": f"web_{abs(hash(query)) & 0xffffffff:08x}",
            "title": query[:120],
            "excerpt": answer[:500],
            "source_url": sources[0]["uri"] if sources else "",
            "published_at": "",
            "score": 1.0,
            "_source_table": "web",
        })
    for s in sources[:max_results]:
        chunks.append({
            "chunk_id": f"web_src_{abs(hash(s['uri'])) & 0xffffffff:08x}",
            "title": s["title"],
            "excerpt": s["title"],
            "source_url": s["uri"],
            "published_at": "",
            "score": 0.8,
            "_source_table": "web",
        })
    if not chunks:
        raise ValueError("Gemini grounding returned no content")
    return chunks


def _select_search_provider():
    """Pick the web-search backend. STOXY_WEBSEARCH_PROVIDER (gemini|tavily) wins;
    else auto: prefer Gemini grounding (free-ish, reuses key), then Tavily. None when
    no provider is configured → web_search degrades gracefully."""
    pref = os.getenv("STOXY_WEBSEARCH_PROVIDER", "").strip().lower()
    if pref == "gemini":
        return _gemini_grounded_search
    if pref == "tavily":
        return _do_tavily_search
    if pref == "none":
        return None
    if os.getenv("GEMINI_API_KEY"):
        return _gemini_grounded_search
    if os.getenv("TAVILY_API_KEY"):
        return _do_tavily_search
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def web_search(
    user_id: str,
    query: str,
    max_results: int = 5,
    *,
    enforce_tier_gate: bool = True,
) -> WebSearchResult:
    """
    Perform a Tavily web search for a Pro+ user.

    Args:
        user_id:           Scoped user ID
        query:             Search query
        max_results:       Max web results (capped at 5)
        enforce_tier_gate: If True, reject non-Pro+ users with requires_upgrade=True

    Returns:
        WebSearchResult — check .available and .requires_upgrade before using .results
    """
    if enforce_tier_gate and not is_pro_plus(user_id):
        return WebSearchResult(
            available=False,
            query=query,
            requires_upgrade=True,
            error="Web search is a Pro+ feature. Upgrade to access real-time web results.",
        )

    provider = _select_search_provider()
    if provider is None:
        return WebSearchResult(
            available=False,
            query=query,
            error="No web search provider configured (set GEMINI_API_KEY, or STOXY_WEBSEARCH_PROVIDER).",
        )

    # Day-scoped cache (shared across users): a cached hit is ~instant, costs no
    # quota, and survives transient grounding failures. Web news isn't user-specific.
    from services.retrieval import web_cache
    cache_key = web_cache.make_key(query)
    cached = web_cache.cache_get(cache_key)
    if cached is not None:
        # Cache hit: skip BOTH the provider call AND the quota DB round-trip — a hit
        # consumes no quota, so there's no reason to read it (keeps hits ~instant).
        return WebSearchResult(available=True, query=query, results=cached)

    remaining = get_remaining_quota(user_id)
    if remaining <= 0:
        return WebSearchResult(
            available=False,
            query=query,
            used_this_month=_MONTHLY_CAP,
            remaining_quota=0,
            error=f"Monthly web search quota ({_MONTHLY_CAP}/month) exhausted. Resets on the 1st.",
        )

    try:
        chunks = provider(query, max_results)
        web_cache.cache_set(cache_key, chunks)  # day-scoped; serves later turns/users
        # Count only successful searches against the quota (don't burn it on failures).
        new_count = _increment_quota(user_id)
        return WebSearchResult(
            available=True,
            query=query,
            results=chunks,
            used_this_month=new_count,
            remaining_quota=max(0, _MONTHLY_CAP - new_count),
        )
    except (ImportError, ValueError) as exc:
        logger.warning("web search provider unavailable: %s", exc)
        return WebSearchResult(
            available=False,
            query=query,
            error=str(exc),
        )
    except Exception as exc:
        logger.error("web search failed (query=%r): %s", query, exc)
        return WebSearchResult(
            available=False,
            query=query,
            error=f"Web search failed: {exc}",
        )
