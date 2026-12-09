"""
Digest resilience — covered symbols must never report "couldn't retrieve" (NR1).

Root cause this locks (2026-06-17):
  - The chat get_symbol_digest path called build_symbol_digest(), which makes a
    NESTED LLM complete() call for the prose summary. Under load (Gemini 503s)
    this extra per-turn LLM call made the tool intermittently slow/failing, even
    though P/E for a covered NIFTY large-cap sits on disk in the parquet.
  - _load_features did a bare pd.read_parquet with no retry; a transient read
    error silently dropped a covered symbol to the yfinance "lite" path, whose
    fundamentals are None when yfinance is rate-limited.

Fixes:
  - build_symbol_digest(symbol, include_summary=True): chat passes False to skip
    the nested LLM call (it synthesises its own answer from structured data).
  - _load_features retries a transient parquet read before giving up.
  - _tool_get_symbol_digest degrades to on-disk fundamentals for a covered
    symbol instead of returning a bare error.
"""
import contextlib
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest


def _tcs_df() -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.to_datetime(["2026-06-13", "2026-06-14", "2026-06-15"]),
        "close": [1300.0, 1305.0, 1307.4],
        "scrn_pe": [15.0, 15.1, 15.2],
        "scrn_pb": [3.0, 3.0, 3.1],
        "scrn_roe": [40.0, 40.0, 41.0],
    })


def setup_function(_):
    """Every test here asserts build-TIME behaviour (dividend budget, cold-cache
    latency), so each must start from a cold digest cache — the per-(symbol, day)
    covered-path cache in build_symbol_digest must never leak a warm result across
    tests. Mirrors test_lite_digest_cache.py clearing _LITE_DIGEST_CACHE."""
    import services.digest.symbol_digest as sd
    sd._SYMBOL_DIGEST_CACHE.clear()


@contextlib.contextmanager
def _stub_heavy_builders(sd):
    """Stub the IO/column-heavy digest sub-builders so tests stay hermetic."""
    with patch.object(sd, "_price_action", return_value={"close": 1307.4}), \
         patch.object(sd, "_sector_context", return_value={}), \
         patch.object(sd, "_ml_coverage", return_value={}), \
         patch.object(sd, "_build_news_headlines", return_value=[]), \
         patch.object(sd, "_technical_indicators", return_value={}), \
         patch.object(sd, "_fundamental_anchors", return_value={}), \
         patch.object(sd, "_series", return_value={}):
        yield


def test_chat_digest_skips_nested_llm_summary():
    """include_summary=False must NOT make the nested LLM call, but still return P/E."""
    import services.digest.symbol_digest as sd

    fake_complete = MagicMock(return_value="some summary")
    with patch.object(sd, "_load_features", return_value=_tcs_df()), \
         _stub_heavy_builders(sd), \
         patch("services.llm.claude_provider.complete", fake_complete):
        result = sd.build_symbol_digest("TCS", include_summary=False)

    fake_complete.assert_not_called()
    assert result["fundamentals"]["pe_ratio"] == 15.2


def test_digest_default_still_includes_summary():
    """Default (API/digest path) preserves the LLM summary contract."""
    import services.digest.symbol_digest as sd

    fake_complete = MagicMock(return_value="A plain-English read on TCS.")
    with patch.object(sd, "_load_features", return_value=_tcs_df()), \
         _stub_heavy_builders(sd), \
         patch("services.llm.claude_provider.complete", fake_complete):
        result = sd.build_symbol_digest("TCS")

    fake_complete.assert_called_once()
    assert result["plain_english_summary"] == "A plain-English read on TCS."
    assert result["stoxy_read"] == "A plain-English read on TCS."


def test_load_features_retries_transient_read():
    """A transient parquet read error must be retried, not swallowed into None."""
    import services.digest.symbol_digest as sd

    calls = {"n": 0}

    def _flaky_read(path, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("transient: file busy")
        return _tcs_df()

    with patch("os.path.exists", return_value=True), \
         patch("pandas.read_parquet", side_effect=_flaky_read):
        df = sd._load_features("TCS", {"output_dir": "/tmp/x", "date_column": "date"})

    assert df is not None
    assert "scrn_pe" in df.columns
    assert calls["n"] == 2  # retried once


def test_chat_tool_returns_fundamentals_for_covered_symbol_when_llm_down():
    """Covered symbol must never return a bare error; P/E comes from disk."""
    import services.digest.symbol_digest as sd
    from services.llm import tool_catalog

    def _raise(*a, **k):
        raise RuntimeError("gemini 503 under load")

    with patch.object(sd, "_load_features", return_value=_tcs_df()), \
         _stub_heavy_builders(sd), \
         patch("services.llm.claude_provider.complete", side_effect=_raise):
        result = tool_catalog._tool_get_symbol_digest("user-1", "TCS")

    assert "error" not in result
    assert result["fundamentals"]["pe_ratio"] == 15.2


# --- Dividend network call must never block/abort the digest (Y07/Y04 timeout) ---

def test_dividend_fetch_times_out_without_blocking():
    """A slow yfinance dividend call must be abandoned at the timeout, returning {}."""
    import time
    import services.digest.symbol_digest as sd

    def _slow(*a, **k):
        time.sleep(5)
        return {"yield_pct": 1.0}

    with patch.object(sd, "_dividends_cached", side_effect=_slow), \
         patch.object(sd, "_DIVIDEND_FETCH_TIMEOUT_S", 0.5):
        start = time.time()
        out = sd._dividends("ITC", 100.0)
        elapsed = time.time() - start

    assert out == {}
    # The stub sleeps 5s; returning materially sooner proves the timeout fired.
    # Deliberately not a tight wall-clock bound — CPU contention on a shared
    # runner inflates elapsed without the timeout having failed.
    assert elapsed < 4.0, f"dividend fetch blocked {elapsed:.1f}s instead of timing out"


def test_digest_returns_fundamentals_when_dividends_time_out():
    """P/E (local parquet) must surface even if the dividend network call hangs."""
    import time
    import services.digest.symbol_digest as sd

    def _slow(*a, **k):
        time.sleep(5)
        return {"yield_pct": 1.0}

    with patch.object(sd, "_load_features", return_value=_tcs_df()), \
         _stub_heavy_builders(sd), \
         patch.object(sd, "_dividends_cached", side_effect=_slow), \
         patch.object(sd, "_DIVIDEND_FETCH_TIMEOUT_S", 0.5), \
         patch("services.llm.claude_provider.complete", return_value=None):
        start = time.time()
        result = sd.build_symbol_digest("TCS", include_summary=False)
        elapsed = time.time() - start

    assert result["fundamentals"]["pe_ratio"] == 15.2   # local data, not blocked
    assert result["dividends"] == {}                    # degraded, not fatal
    # Degradation (the two asserts above) is the actual guarantee. The bound
    # only rules out having waited on the stub's full 5s sleep.
    assert elapsed < 4.0


# --- Q1 (2026-06-18): cold dividend latency must never exceed the chat budget ---

def test_digest_uses_tight_budget_not_full_fetch_timeout():
    """The digest hot path must cap the dividend wait at _DIGEST_DIVIDEND_BUDGET_S,
    NOT the (longer) full _DIVIDEND_FETCH_TIMEOUT_S. A cold yfinance call slower
    than the digest budget but faster than the full timeout must be abandoned, so
    get_symbol_digest stays well under the <2s acceptance.
    """
    import time
    import services.digest.symbol_digest as sd

    def _slow(*a, **k):
        # Slower than the digest budget (0.3s) but faster than the full timeout (5s).
        time.sleep(1.0)
        return {"annual_rupees": 5.0, "info_price": 100.0, "history": []}

    with patch.object(sd, "_load_features", return_value=_tcs_df()), \
         _stub_heavy_builders(sd), \
         patch.object(sd, "_dividends_cached", side_effect=_slow), \
         patch.object(sd, "_DIGEST_DIVIDEND_BUDGET_S", 0.3), \
         patch.object(sd, "_DIVIDEND_FETCH_TIMEOUT_S", 5.0), \
         patch("services.llm.claude_provider.complete", return_value=None):
        start = time.time()
        result = sd.build_symbol_digest("TCS", include_summary=False)
        elapsed = time.time() - start

    # Used the tight 0.3s budget → abandoned the 1.0s fetch → no dividend block.
    assert result["dividends"] == {}
    assert result["fundamentals"]["pe_ratio"] == 15.2
    # If it had (wrongly) used the 5s full timeout it would have waited the full
    # 1.0s sleep and INCLUDED dividends; the tight budget keeps it well under that.
    assert elapsed < 3.0, f"digest waited {elapsed:.2f}s — tight budget not applied"


@pytest.mark.requires_generated_data
def test_digest_makes_no_network_call_when_dividend_cached():
    """Once the per-(symbol, day) dividend cache is primed, building the digest
    must make NO live yfinance call — the lru_cache short-circuits before the
    network. (Acceptance: 'no live network call happens when a cached digest
    exists.')
    """
    from datetime import date
    import services.digest.symbol_digest as sd

    sd._dividends_cached.cache_clear()
    day = date.today().isoformat()

    # Prime the cache with one controlled fetch (fake yfinance, no real network).
    idx = pd.to_datetime(["2026-03-01"]).tz_localize("UTC")
    fake_tk = MagicMock()
    fake_tk.dividends = pd.Series([5.0], index=idx)
    fake_tk.info = {"trailingAnnualDividendRate": 5.0, "currentPrice": 100.0}
    with patch("yfinance.Ticker", return_value=fake_tk) as prime:
        sd._dividends_cached("TCS", day)
    assert prime.called  # the prime really did the (only) network read

    # Now build the digest: yfinance.Ticker must NOT be touched again.
    boom = MagicMock(side_effect=AssertionError("live yfinance call made despite cache"))
    try:
        with patch.object(sd, "_load_features", return_value=_tcs_df()), \
             _stub_heavy_builders(sd), \
             patch("yfinance.Ticker", boom), \
             patch("services.llm.claude_provider.complete", return_value=None):
            result = sd.build_symbol_digest("TCS", include_summary=False)
    finally:
        sd._dividends_cached.cache_clear()  # don't leak cache into other tests

    boom.assert_not_called()
    # Dividend block came straight from the warm cache.
    assert result["dividends"].get("yield_pct") is not None
    assert result["fundamentals"]["pe_ratio"] == 15.2
