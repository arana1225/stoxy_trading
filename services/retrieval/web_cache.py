"""Day-scoped web-search result cache (Caveats 1 + 4).

Web-grounded answers are slow (~21-31s) and each costs a Gemini grounded call.
Caching by (normalised query, day) makes repeats ~instant, cuts cost/quota, and
masks transient grounding failures (a cached hit needs no live call). Shared via
Redis when REDIS_URL is set; otherwise a per-process TTL dict. Mirrors the
Redis-or-in-process pattern already used in services/portfolio/sync.py.

Results are user-agnostic (web news isn't user-specific), so the cache is shared
across users — a popular query is grounded once per day for everyone.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from datetime import date
from typing import Optional

logger = logging.getLogger("stoxy.retrieval.web_cache")

# Positive results live ~a day; negative (empty) results expire sooner so fresh
# news that appears later the same day can still be picked up.
_TTL_DEFAULT = int(os.getenv("STOXY_WEBSEARCH_CACHE_TTL", "86400"))       # 24h
_TTL_NEGATIVE = int(os.getenv("STOXY_WEBSEARCH_CACHE_TTL_EMPTY", "7200"))  # 2h

_mem: dict[str, tuple[float, list]] = {}


def make_key(query: str) -> str:
    norm = " ".join((query or "").lower().split())
    h = hashlib.sha1(norm.encode()).hexdigest()[:16]
    return f"websearch:{date.today().isoformat()}:{h}"


def ttl_for(value: list) -> int:
    """Shorter TTL for empty (negative) results."""
    return _TTL_NEGATIVE if not value else _TTL_DEFAULT


def _redis():
    url = os.getenv("REDIS_URL", "")
    if not url:
        return None
    try:
        import redis  # type: ignore[import]
        return redis.from_url(url, decode_responses=True)
    except Exception as exc:
        logger.debug("web_cache redis unavailable: %s", exc)
        return None


def cache_get(key: str) -> Optional[list]:
    """Return cached value (incl. cached []), or None on miss."""
    r = _redis()
    if r is not None:
        try:
            raw = r.get(key)
            return json.loads(raw) if raw is not None else None
        except Exception as exc:
            logger.debug("web_cache get failed: %s", exc)
            return None
    item = _mem.get(key)
    if item is None:
        return None
    expiry, value = item
    if expiry < time.time():
        _mem.pop(key, None)
        return None
    return value


def cache_set(key: str, value: list, ttl: Optional[int] = None) -> None:
    ttl = ttl_for(value) if ttl is None else ttl
    r = _redis()
    if r is not None:
        try:
            r.setex(key, ttl, json.dumps(value))
            return
        except Exception as exc:
            logger.debug("web_cache set failed: %s", exc)
    _mem[key] = (time.time() + ttl, value)


def clear() -> None:
    """Test helper — clears the in-process cache."""
    _mem.clear()
