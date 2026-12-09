"""Web search is provider-pluggable — Gemini grounding default, Tavily optional.

Beta uses Gemini Google-Search grounding (reuses GEMINI_API_KEY) instead of paid
Tavily. STOXY_WEBSEARCH_PROVIDER overrides; auto-selection prefers whichever key is
present. Locks the selection logic + graceful 'no provider' degrade.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_explicit_provider_override(monkeypatch):
    from services.retrieval import tier3_websearch as t3
    monkeypatch.setenv("STOXY_WEBSEARCH_PROVIDER", "gemini")
    assert t3._select_search_provider() is t3._gemini_grounded_search
    monkeypatch.setenv("STOXY_WEBSEARCH_PROVIDER", "tavily")
    assert t3._select_search_provider() is t3._do_tavily_search


def test_auto_prefers_gemini_when_key_present(monkeypatch):
    from services.retrieval import tier3_websearch as t3
    monkeypatch.delenv("STOXY_WEBSEARCH_PROVIDER", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    assert t3._select_search_provider() is t3._gemini_grounded_search


def test_auto_none_when_no_keys(monkeypatch):
    from services.retrieval import tier3_websearch as t3
    monkeypatch.delenv("STOXY_WEBSEARCH_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    assert t3._select_search_provider() is None


def test_web_search_uses_selected_provider(monkeypatch):
    from services.retrieval import tier3_websearch as t3
    monkeypatch.setattr(t3, "is_pro_plus", lambda uid: True)
    monkeypatch.setattr(t3, "get_remaining_quota", lambda uid: 10)
    monkeypatch.setattr(t3, "_increment_quota", lambda uid: 1)
    monkeypatch.setattr(t3, "_select_search_provider",
                        lambda: (lambda q, n: [{"title": "t", "excerpt": "e", "source_url": "u",
                                                "chunk_id": "c", "published_at": "", "_source_table": "web"}]))
    res = t3.web_search("user1", "why is INFY falling")
    assert res.available is True
    assert len(res.results) == 1


def test_web_search_unavailable_when_no_provider(monkeypatch):
    from services.retrieval import tier3_websearch as t3
    monkeypatch.setattr(t3, "is_pro_plus", lambda uid: True)
    monkeypatch.setattr(t3, "get_remaining_quota", lambda uid: 10)
    monkeypatch.setattr(t3, "_increment_quota", lambda uid: 1)
    monkeypatch.setattr(t3, "_select_search_provider", lambda: None)
    res = t3.web_search("user1", "q")
    assert res.available is False


def test_web_search_caches_and_skips_quota_on_hit(monkeypatch):
    """Second identical query is served from cache — no provider call, no quota burn."""
    from services.retrieval import tier3_websearch as t3, web_cache
    monkeypatch.setattr(web_cache, "_redis", lambda: None)  # hermetic: in-process cache
    web_cache.clear()
    prov_calls = {"n": 0}
    inc_calls = {"n": 0}

    def prov(q, n):
        prov_calls["n"] += 1
        return [{"title": "t", "excerpt": "e", "source_url": "u",
                 "chunk_id": "c", "published_at": "", "_source_table": "web"}]

    monkeypatch.setattr(t3, "is_pro_plus", lambda uid: True)
    monkeypatch.setattr(t3, "get_remaining_quota", lambda uid: 10)
    monkeypatch.setattr(t3, "_increment_quota",
                        lambda uid: (inc_calls.__setitem__("n", inc_calls["n"] + 1), inc_calls["n"])[1])
    monkeypatch.setattr(t3, "_select_search_provider", lambda: prov)

    r1 = t3.web_search("u1", "why is INFY falling today")
    r2 = t3.web_search("u2", "why is INFY falling today")  # different user, same query
    web_cache.clear()
    assert r1.available and r2.available
    assert prov_calls["n"] == 1   # second hit served from cache
    assert inc_calls["n"] == 1    # cached hit consumed no quota
