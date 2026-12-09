"""Lite-digest caching for uncovered symbols (NSE-500 beta efficiency).

For symbols outside the feature-parquet universe, build_symbol_digest falls back
to build_lite_digest(), which does a full live yfinance rebuild (price history +
fundamentals + news). At NSE-500 scale ~450 symbols are uncovered until the data
backfill runs, so an uncached lite digest means a live fetch on every chat turn.

This caches lite digests per (symbol, trading-day):
  * a second call the same day hits the cache (no second live fetch);
  * a FAILED/degraded result (no price data) is NOT cached — the next call retries;
  * the returned dict is a copy, so a caller mutating it cannot poison the cache.

Hermetic — the underlying live builder is monkeypatched; no network.
"""
from __future__ import annotations

import services.digest.symbol_digest as sd


def _ok(symbol):
    return {"symbol": symbol, "price_action": {"close": 100.0},
            "fundamentals": {"pe_ratio": 20.0}, "coverage_tier": "out_of_coverage"}


def _fail(symbol):
    return {"symbol": symbol, "price_action": {},
            "fundamentals": {"pe_ratio": None}, "coverage_tier": "out_of_coverage"}


def setup_function(_):
    sd._LITE_DIGEST_CACHE.clear()


def test_second_call_same_day_hits_cache(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol):
        calls["n"] += 1
        return _ok(symbol)

    monkeypatch.setattr(sd, "_build_lite_digest_uncached", _counter)

    sd.build_lite_digest("ABCDE")
    sd.build_lite_digest("ABCDE")
    assert calls["n"] == 1, "second same-day call must be served from cache"


def test_failed_result_is_not_cached(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol):
        calls["n"] += 1
        return _fail(symbol)

    monkeypatch.setattr(sd, "_build_lite_digest_uncached", _counter)

    sd.build_lite_digest("FAILS")
    sd.build_lite_digest("FAILS")
    assert calls["n"] == 2, "a degraded (no price) result must NOT be cached"


def test_returns_copy_not_cached_object(monkeypatch):
    monkeypatch.setattr(sd, "_build_lite_digest_uncached", lambda s: _ok(s))

    first = sd.build_lite_digest("COPYX")
    first["price_action"]["close"] = -999  # caller mutates
    second = sd.build_lite_digest("COPYX")
    assert second["price_action"]["close"] == 100.0, "cache must not be poisoned by caller mutation"


def test_distinct_symbols_each_fetched(monkeypatch):
    calls = {"n": 0}

    def _counter(symbol):
        calls["n"] += 1
        return _ok(symbol)

    monkeypatch.setattr(sd, "_build_lite_digest_uncached", _counter)
    sd.build_lite_digest("AAA")
    sd.build_lite_digest("BBB")
    assert calls["n"] == 2
