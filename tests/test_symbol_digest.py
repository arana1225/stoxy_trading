"""Unit tests for services/digest/symbol_digest.py — Commit 1 fixes.

Covers the five backend bugs that caused TATA Steel inline expansion to render empty:
  1. technical_indicators block added (frontend SignalBars reads this)
  2. stoxy_read alias of plain_english_summary
  3. _fundamentals field_map picks up scrn_pe / scrn_pb / scrn_roe / fund_debt_to_equity
  4. _corporate_actions filters on *_event_flag, not raw split_ratio=1
  5. _insider_activity filters on insider_net_shares != 0, not insider_feature_coverage=1
"""
from __future__ import annotations

import pandas as pd
import pytest

from services.digest.symbol_digest import (
    _corporate_actions,
    _fundamentals,
    _insider_activity,
    _technical_indicators,
    build_symbol_digest,
)


@pytest.fixture
def cfg():
    return {"date_column": "date", "price_column": "close"}


@pytest.fixture
def df_with_events():
    """A 5-row dataframe with one real dividend event, one real split, one buyback."""
    return pd.DataFrame({
        "date": pd.to_datetime([
            "2026-04-26", "2026-04-27", "2026-04-28", "2026-04-29", "2026-04-30",
        ]),
        # Most rows: split_ratio=1 (no split baseline), dividend_event_flag=0
        "dividend_event_flag": [0, 1, 0, 0, 0],
        "dividend_amount": [0, 2.5, 0, 0, 0],
        "split_event_flag": [0, 0, 0, 1, 0],
        "split_ratio": [1, 1, 1, 5, 1],
        "buyback_event_flag": [0, 0, 0, 0, 1],
        "insider_net_shares": [0, 0, 50000, 0, -25000],
        "avg_insider_price": [0, 0, 215.5, 0, 220.0],
        "insider_feature_coverage": [1.0, 1.0, 1.0, 1.0, 1.0],
    })


def test_corporate_actions_filters_event_flags_only(df_with_events, cfg):
    """Filter on *_event_flag, NOT on split_ratio (which is 1 baseline for every row)."""
    actions = _corporate_actions(df_with_events, cfg)
    types = [a["action_type"] for a in actions]
    # Should pick up dividend, stock split, buyback — but NOT the 2 rows with split_ratio=1 & all flags=0
    assert "Dividend" in types
    assert "Stock split" in types
    assert "Buyback" in types
    assert len(actions) == 3  # exactly 3 real events, not 5 noise rows


def test_corporate_actions_normalized_shape(df_with_events, cfg):
    """Output dicts must have date, action_type, description — not raw column names."""
    actions = _corporate_actions(df_with_events, cfg)
    for a in actions:
        assert set(a.keys()) == {"date", "action_type", "description"}
        # Date format must be YYYY-MM-DD (10 chars)
        assert len(a["date"]) == 10


def test_corporate_actions_dividend_description(df_with_events, cfg):
    actions = _corporate_actions(df_with_events, cfg)
    div = next(a for a in actions if a["action_type"] == "Dividend")
    assert "₹2.50" in div["description"]


def test_insider_activity_filters_zero_share_rows(df_with_events, cfg):
    """Only return rows with insider_net_shares != 0. Coverage indicator must not pass through."""
    activity = _insider_activity(df_with_events, cfg)
    # df has 2 non-zero rows: 50000 and -25000
    assert len(activity) == 2
    shares_set = {a["insider_net_shares"] for a in activity}
    assert shares_set == {50000, -25000}


def test_insider_activity_normalized_shape(df_with_events, cfg):
    activity = _insider_activity(df_with_events, cfg)
    for a in activity:
        assert set(a.keys()) == {"date", "insider_net_shares", "avg_insider_price"}
        assert isinstance(a["insider_net_shares"], int)


def test_fundamentals_picks_up_scrn_columns():
    """_fundamentals must read scrn_pe / scrn_pb / scrn_roe / fund_debt_to_equity, not legacy aliases."""
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-05-10"]),
        "scrn_pe": [22.8],
        "scrn_pb": [1.5],
        "scrn_roe": [11.9],
        "fund_debt_to_equity": [0.904],
        "fund_dividend_yield": [2.4],
    })
    result = _fundamentals(df)
    assert result["pe_ratio"] == 22.8
    assert result["pb_ratio"] == 1.5
    assert result["roe"] == 11.9
    assert result["debt_equity"] == 0.904
    assert result["dividend_yield"] == 2.4


def test_fundamentals_returns_none_when_missing():
    """When no fundamental columns exist, all values must be None (frontend handles that)."""
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-05-10"]),
        "close": [212.0],
    })
    result = _fundamentals(df)
    assert result["pe_ratio"] is None
    assert result["pb_ratio"] is None


def test_technical_indicators_returns_5_keys():
    """Even when input is sparse, the function returns the 5 expected keys for SignalBars."""
    df = pd.DataFrame({
        "date": pd.to_datetime(pd.date_range("2026-01-01", periods=60)),
        "return_21d": [i * 0.001 for i in range(60)],
    })
    indicators = _technical_indicators(df)
    expected = {"momentum_score", "valuation_score", "quality_score", "sentiment_score", "insider_score"}
    assert expected.issubset(set(indicators.keys()))
    # Momentum should produce a score (we have varying return_21d series)
    assert indicators["momentum_score"] is not None
    assert 0 <= indicators["momentum_score"] <= 10


def test_technical_indicators_empty_df():
    """Empty dataframe returns empty dict (frontend handles missing keys gracefully)."""
    result = _technical_indicators(pd.DataFrame())
    assert result == {}


def test_build_news_headlines_falls_back_to_yfinance(monkeypatch):
    """G-g: when the tier-2 news index returns nothing for a symbol, the holding card
    must fall back to yfinance news (the same source the lite digest uses) instead of
    rendering 'no recent news in our index'."""
    import services.digest.symbol_digest as sd
    from unittest.mock import MagicMock

    # tier-2 index empty for this symbol
    monkeypatch.setattr(
        "services.retrieval.tier2_search.search_news", lambda **kw: [], raising=False
    )
    tk = MagicMock()
    tk.news = [{
        "content": {
            "title": "ACME wins large export order",
            "summary": "Order details.",
            "canonicalUrl": {"url": "https://example.com/acme"},
            "pubDate": "2026-06-20T00:00:00Z",
        }
    }]
    monkeypatch.setattr("yfinance.Ticker", lambda *a, **k: tk)

    out = sd._build_news_headlines("ACME")
    assert len(out) == 1
    assert out[0]["title"] == "ACME wins large export order"
    assert out[0]["safety_class"] == "clean"
    assert out[0]["source_url"] == "https://example.com/acme"


def test_build_news_headlines_prefers_tier2_when_present(monkeypatch):
    """When the tier-2 index has news, it is used as-is (no yfinance fallback)."""
    import services.digest.symbol_digest as sd
    monkeypatch.setattr(
        "services.retrieval.tier2_search.search_news",
        lambda **kw: [{
            "title": "Indexed headline", "excerpt": "x",
            "source_url": "https://nse.example/a", "published_at": "2026-06-25",
            "safety_class": "clean",
        }],
        raising=False,
    )
    # If yfinance were called it would raise — proving tier-2 was preferred.
    def _boom(*a, **k):
        raise AssertionError("yfinance must not be called when tier-2 has news")
    monkeypatch.setattr("yfinance.Ticker", _boom)
    out = sd._build_news_headlines("ACME")
    assert out[0]["title"] == "Indexed headline"


def test_factor_anchor_momentum_value_in_percent_units():
    """B2: momentum (21d return) anchor must expose its value in *percent* units
    (e.g. 5.9), not the raw fraction (0.059). unit 'pct' means 'already a percentage'
    across all anchors, so the frontend renders it identically to ROE without a
    per-dimension multiply hack."""
    df = pd.DataFrame({
        "date": pd.to_datetime(pd.date_range("2026-01-01", periods=60)),
        "return_21d": [i * 0.001 for i in range(60)],  # last row = 0.059 fraction
    })
    anchors = _technical_indicators(df)["factor_anchors"]
    mom = anchors["momentum"]
    assert mom["unit"] == "pct"
    # 0.059 fraction → 5.9% in percent units (the bug rendered 0.059 → 0.06%)
    assert mom["value"] == pytest.approx(5.9, abs=0.2)
    # quartile range must also be in percent units, not fractions
    assert mom["range"]["p90"] > 1.0


def test_technical_indicators_zero_variance_returns_none():
    """When a series has zero variance (e.g. scrn_pe duplicated across rows),
    percentile is not meaningful — score must be None, not 5 or 10."""
    df = pd.DataFrame({
        "date": pd.to_datetime(pd.date_range("2026-01-01", periods=60)),
        "return_21d": [0.05] * 60,  # zero variance
    })
    result = _technical_indicators(df)
    assert result["momentum_score"] is None


def test_build_symbol_digest_exposes_stoxy_read_alias(monkeypatch):
    """build_symbol_digest must include `stoxy_read` field mirroring plain_english_summary."""
    from services.digest import symbol_digest

    # Stub LLM so test doesn't hit the API
    monkeypatch.setattr(
        "services.llm.claude_provider.complete",
        lambda prompt: "test summary",
        raising=False,
    )

    # Use a real feature parquet from the test fixture symbols (TATASTEEL exists in features dir)
    result = symbol_digest.build_symbol_digest("TATASTEEL")
    if "error" in result:
        pytest.skip("TATASTEEL features parquet not available in this env")
    assert "stoxy_read" in result
    assert "plain_english_summary" in result
    # The alias should mirror the LLM output (or both None when LLM unavailable)
    assert result["stoxy_read"] == result["plain_english_summary"]


def test_build_symbol_digest_includes_technical_indicators():
    """The digest output must include a technical_indicators dict for covered symbols."""
    from services.digest import symbol_digest
    result = symbol_digest.build_symbol_digest("TATASTEEL")
    if "error" in result:
        pytest.skip("TATASTEEL features parquet not available in this env")
    assert "technical_indicators" in result
    assert isinstance(result["technical_indicators"], dict)


# ---------------------------------------------------------------------------
# Fundamentals freshness labeling (NR/X15: stale P/E shown beside fresh price)
# ---------------------------------------------------------------------------

def test_fundamentals_as_of_anchored_to_price_date_and_flagged_stale():
    """as_of = price_date - age_days; a materially old block is flagged + noted."""
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-06-15"]),
        "scrn_pe": [22.4],
        "fundamentals_age_days": [76.0],
    })
    result = _fundamentals(df)
    assert result["as_of"] == "2026-03-31"          # 2026-06-15 minus 76 days
    assert result["refresh_date"] == "2026-03-31"   # backward-compat alias kept
    assert result["age_days"] == 76
    assert result["is_stale_vs_price"] is True
    assert result.get("staleness_note")             # human-readable note present
    assert "2026-03-31" in result["staleness_note"]


def test_fundamentals_recent_block_not_flagged():
    """A recently refreshed fundamentals block carries as_of but no stale flag/note."""
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-06-15"]),
        "scrn_pe": [22.4],
        "fundamentals_age_days": [5.0],
    })
    result = _fundamentals(df)
    assert result["as_of"] == "2026-06-10"
    assert result["is_stale_vs_price"] is False
    assert result.get("staleness_note") in (None, "")


def test_fundamentals_no_age_column_safe():
    """No age column → as_of None, not stale, no crash."""
    df = pd.DataFrame({"date": pd.to_datetime(["2026-06-15"]), "scrn_pe": [22.4]})
    result = _fundamentals(df)
    assert result["as_of"] is None
    assert result["is_stale_vs_price"] is False


# ---------------------------------------------------------------------------
# Dividend yield / history surfacing (X23: ITC dividends missing)
# ---------------------------------------------------------------------------

def _fake_yf_ticker(amounts_by_date: dict, info: dict):
    import pandas as pd
    from unittest.mock import MagicMock
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz="Asia/Kolkata") for d in amounts_by_date])
    ser = pd.Series(list(amounts_by_date.values()), index=idx)
    tk = MagicMock()
    tk.dividends = ser
    tk.info = info
    return tk


def test_dividends_block_yield_and_history():
    import services.digest.symbol_digest as sd
    from unittest.mock import patch
    sd._dividends_cached.cache_clear()
    now = pd.Timestamp.now()
    payouts = {
        (now - pd.Timedelta(days=300)).strftime("%Y-%m-%d"): 6.50,
        (now - pd.Timedelta(days=20)).strftime("%Y-%m-%d"): 8.00,
        (now - pd.Timedelta(days=800)).strftime("%Y-%m-%d"): 5.00,  # outside TTM
    }
    tk = _fake_yf_ticker(payouts, {"dividendYield": 5.56})
    with patch("yfinance.Ticker", return_value=tk):
        out = sd._dividends("ITC", last_close=290.0)
    assert out["history"]                       # payout history surfaced
    assert out["ttm_amount"] == 14.5            # 6.50 + 8.00 within trailing 12m
    assert out["yield_pct"] is not None
    assert out["source"] == "yfinance"


def test_dividends_empty_when_none():
    import services.digest.symbol_digest as sd
    from unittest.mock import patch
    sd._dividends_cached.cache_clear()
    tk = _fake_yf_ticker({}, {})
    with patch("yfinance.Ticker", return_value=tk):
        out = sd._dividends("SOMECO", last_close=100.0)
    assert out == {}                            # no fabrication when no data


def test_fundamentals_picks_up_fund_prefixed_dividend_yield():
    """Field-map must match the actual column name fund_metric_dividend_yield_indicated."""
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-06-15"]),
        "fund_metric_dividend_yield_indicated": [3.2],
    })
    assert _fundamentals(df)["dividend_yield"] == 3.2


# ---------------------------------------------------------------------------
# Dividend yield must be sane (Y10: BAJFINANCE showed 56%, real ~0.56%)
# ---------------------------------------------------------------------------

def test_dividend_yield_annual_payer_window_edge_not_inflated():
    """BAJFINANCE: last payout >365d ago → no TTM; must use trailing-annual/price,
    NOT mis-normalise yfinance dividendYield (0.56 means 0.56%, not 56%)."""
    import services.digest.symbol_digest as sd
    from unittest.mock import patch
    sd._dividends_cached.cache_clear()
    old = pd.Timestamp.now(tz="Asia/Kolkata") - pd.Timedelta(days=383)
    payouts = {old.strftime("%Y-%m-%d"): 4.4}
    info = {"dividendYield": 0.56, "trailingAnnualDividendRate": 5.4, "currentPrice": 958.4}
    tk = _fake_yf_ticker(payouts, info)
    with patch("yfinance.Ticker", return_value=tk):
        out = sd._dividends("BAJFINANCE", last_close=958.4)
    assert out["yield_pct"] is not None
    assert 0.3 <= out["yield_pct"] <= 1.0, f"expected ~0.56%, got {out['yield_pct']}"


def test_dividend_yield_implausible_is_suppressed():
    """A computed yield beyond the sane band (>15%) must be flagged, not served."""
    import services.digest.symbol_digest as sd
    from unittest.mock import patch
    sd._dividends_cached.cache_clear()
    # Bad price (e.g. unadjusted) → trailing-annual/price = 30/50 = 60%, implausible.
    info = {"dividendYield": 0.5, "trailingAnnualDividendRate": 30.0, "currentPrice": 50.0}
    tk = _fake_yf_ticker({}, info)
    with patch("yfinance.Ticker", return_value=tk):
        out = sd._dividends("WEIRD", last_close=50.0)
    assert out.get("yield_pct") is None  # suppressed rather than serving 60%
