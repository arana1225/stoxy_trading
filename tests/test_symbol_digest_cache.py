"""Covered-path caching for build_symbol_digest (expansion-panel latency).

The Daily Brief digest for a *covered* symbol rebuilds the full feature-derived
payload AND runs a live LLM narrative (`stoxy_read`) on every call. The dashboard
holding/watchlist expansion hits GET /digest/{symbol} on every open, so without a
cache each re-open re-runs the multi-second LLM round-trip.

This caches covered digests per (symbol, include_summary, trading-day):
  * a second same-day call hits the cache (no rebuild, no second LLM call);
  * a FAILED/degraded result (no price data) is NOT cached — the next call retries;
  * when include_summary=True, a result whose LLM narrative failed (stoxy_read None)
    is NOT cached — a transient LLM blip must not suppress the narrative all day;
  * include_summary True/False are cached under distinct keys (the chat path uses
    include_summary=False and has no narrative);
  * the returned dict is a copy, so a caller mutating it cannot poison the cache.

Hermetic — the underlying builder is monkeypatched; no network, no LLM.
"""
from __future__ import annotations

import pytest

import services.digest.symbol_digest as sd

pytestmark = [pytest.mark.unit]


def _ok(symbol, include_summary=True):
    return {
        "symbol": symbol,
        "coverage_tier": "covered",
        "price_action": {"close": 100.0},
        "fundamentals": {"pe_ratio": 20.0},
        "stoxy_read": "A plain-English read." if include_summary else None,
    }


def _fail(symbol, include_summary=True):
    return {"symbol": symbol, "coverage_tier": "covered", "price_action": {}, "stoxy_read": None}


def _no_narrative(symbol, include_summary=True):
    # Covered + priced, but the LLM narrative failed → stoxy_read is None.
    return {"symbol": symbol, "coverage_tier": "covered", "price_action": {"close": 100.0}, "stoxy_read": None}


def setup_function(_):
    sd._SYMBOL_DIGEST_CACHE.clear()


def test_second_call_same_day_hits_cache(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol, include_summary=True):
        calls["n"] += 1
        return _ok(symbol, include_summary)

    monkeypatch.setattr(sd, "_build_symbol_digest_uncached", _counter)

    sd.build_symbol_digest("ABCDE")
    sd.build_symbol_digest("ABCDE")
    assert calls["n"] == 1, "second same-day call must be served from cache"


def test_failed_result_is_not_cached(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol, include_summary=True):
        calls["n"] += 1
        return _fail(symbol, include_summary)

    monkeypatch.setattr(sd, "_build_symbol_digest_uncached", _counter)

    sd.build_symbol_digest("FAILS")
    sd.build_symbol_digest("FAILS")
    assert calls["n"] == 2, "a degraded (no price) result must NOT be cached"


def test_null_narrative_not_cached_when_summary_requested(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol, include_summary=True):
        calls["n"] += 1
        return _no_narrative(symbol, include_summary)

    monkeypatch.setattr(sd, "_build_symbol_digest_uncached", _counter)

    sd.build_symbol_digest("NONARR", include_summary=True)
    sd.build_symbol_digest("NONARR", include_summary=True)
    assert calls["n"] == 2, "a covered result with a failed LLM narrative must NOT be cached"


def test_summary_false_caches_without_narrative(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol, include_summary=True):
        calls["n"] += 1
        return _no_narrative(symbol, include_summary)

    monkeypatch.setattr(sd, "_build_symbol_digest_uncached", _counter)

    # chat path: no narrative expected, so a priced result IS cacheable.
    sd.build_symbol_digest("CHATP", include_summary=False)
    sd.build_symbol_digest("CHATP", include_summary=False)
    assert calls["n"] == 1, "include_summary=False must cache on price data alone"


def test_include_summary_true_false_cached_separately(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol, include_summary=True):
        calls["n"] += 1
        return _ok(symbol, include_summary)

    monkeypatch.setattr(sd, "_build_symbol_digest_uncached", _counter)

    sd.build_symbol_digest("SEPX", include_summary=True)
    sd.build_symbol_digest("SEPX", include_summary=False)
    assert calls["n"] == 2, "True/False must not share a cache entry"


def test_returns_copy_not_cached_object(monkeypatch):
    monkeypatch.setattr(sd, "_build_symbol_digest_uncached", lambda s, include_summary=True: _ok(s, include_summary))

    first = sd.build_symbol_digest("COPYX")
    first["price_action"]["close"] = -999  # caller mutates
    second = sd.build_symbol_digest("COPYX")
    assert second["price_action"]["close"] == 100.0, "cache must not be poisoned by caller mutation"


def test_distinct_symbols_each_fetched(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol, include_summary=True):
        calls["n"] += 1
        return _ok(symbol, include_summary)

    monkeypatch.setattr(sd, "_build_symbol_digest_uncached", _counter)
    sd.build_symbol_digest("AAA")
    sd.build_symbol_digest("BBB")
    assert calls["n"] == 2
