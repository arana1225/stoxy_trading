"""Caveats 1+4 — day-scoped web_search result cache.

Web-grounded answers are slow (21-31s) and cost a Gemini grounded call each time.
Caching the result per (normalized query, day) makes repeats ~instant, cuts cost/
quota, and masks transient grounding failures. Redis when configured, else in-process
TTL dict. Negative results are cached too (don't re-call on a known-empty query).
"""
from __future__ import annotations

import time

import pytest

pytestmark = [pytest.mark.unit]


@pytest.fixture(autouse=True)
def _clear(monkeypatch):
    from services.retrieval import web_cache
    # Force the in-process path so the test is hermetic even when REDIS_URL is set
    # in the environment (api.main load_dotenv pollutes the offline test session).
    monkeypatch.setattr(web_cache, "_redis", lambda: None)
    web_cache.clear()
    yield
    web_cache.clear()


def test_set_get_roundtrip():
    from services.retrieval import web_cache
    k = web_cache.make_key("Why is INFY falling?")
    web_cache.cache_set(k, [{"title": "x"}], ttl=60)
    assert web_cache.cache_get(k) == [{"title": "x"}]


def test_miss_returns_none():
    from services.retrieval import web_cache
    assert web_cache.cache_get(web_cache.make_key("never cached")) is None


def test_key_is_normalized_and_day_scoped():
    from services.retrieval import web_cache
    from datetime import date
    a = web_cache.make_key("  Why is   INFY falling? ")
    b = web_cache.make_key("why is infy falling?")
    assert a == b                       # case/space-insensitive
    assert date.today().isoformat() in a  # day-scoped → rolls over daily


def test_negative_result_is_cached():
    from services.retrieval import web_cache
    k = web_cache.make_key("no news ticker")
    web_cache.cache_set(k, [], ttl=60)
    assert web_cache.cache_get(k) == []   # distinct from a miss (None)


def test_expiry(monkeypatch):
    from services.retrieval import web_cache
    base = time.time()
    monkeypatch.setattr(web_cache.time, "time", lambda: base)
    k = web_cache.make_key("expires soon")
    web_cache.cache_set(k, [{"a": 1}], ttl=10)
    assert web_cache.cache_get(k) == [{"a": 1}]
    monkeypatch.setattr(web_cache.time, "time", lambda: base + 11)  # past TTL
    assert web_cache.cache_get(k) is None
