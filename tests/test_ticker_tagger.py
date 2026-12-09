"""Part 1 Fix 1 — deterministic NSE company-name → ticker tagger.

Root cause (verified 2026-06-22): the news entity extractor was LLM-primary with a
50-ticker exact-symbol regex as its only offline fallback, and there was no
company-name → ticker map anywhere in the repo. Result: 95% of fresh news rows
landed with `tickers: []`. News articles say "Infosys" / "Tata Consultancy", not
"INFY" / "TCS", so neither the LLM-less fallback nor a symbol regex tagged them.

This locks the behaviour of the deterministic tagger that replaces that fallback:
match company NAMES + aliases (not bare symbols) against title + excerpt, with
longest-match-first disambiguation and word-boundary safety against false hits.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_tags_company_by_canonical_name():
    from services.news_pipeline.ticker_tagger import tag
    assert "INFY" in tag("Infosys posts Q1 profit beat", "")
    assert "TCS" in tag("Tata Consultancy Services wins large deal", "")
    assert "RELIANCE" in tag("Reliance Industries to demerge retail arm", "")


def test_tags_from_excerpt_not_only_title():
    from services.news_pipeline.ticker_tagger import tag
    out = tag("Market wrap: Sensex ends higher", "Gains led by HDFC Bank and ICICI Bank")
    assert "HDFCBANK" in out
    assert "ICICIBANK" in out


def test_is_case_insensitive_and_suffix_tolerant():
    from services.news_pipeline.ticker_tagger import tag
    assert "INFY" in tag("infosys ltd guidance cut", "")
    assert "WIPRO" in tag("WIPRO LIMITED buyback record date set", "")


def test_longest_match_disambiguates_related_names():
    from services.news_pipeline.ticker_tagger import tag
    # "HDFC Life" must map to HDFCLIFE, and bare "HDFC" inside it must NOT also
    # tag HDFCBANK (span consumption / longest-first).
    out = tag("HDFC Life Insurance reports VNB growth", "")
    assert "HDFCLIFE" in out
    assert "HDFCBANK" not in out


def test_no_false_positive_on_substring():
    from services.news_pipeline.ticker_tagger import tag
    # "titanium" must not tag TITAN (word boundary), "infosys" substring guard.
    out = tag("Titanium dioxide prices fall on weak demand", "")
    assert "TITAN" not in out


def test_multiple_distinct_tickers():
    from services.news_pipeline.ticker_tagger import tag
    out = tag("Infosys and Wipro both raise hiring", "TCS stays cautious")
    assert {"INFY", "WIPRO", "TCS"}.issubset(set(out))


def test_returns_empty_for_generic_macro_news():
    from services.news_pipeline.ticker_tagger import tag
    assert tag("US minimum wage debate heats up", "") == []
    assert tag("", "") == []
    assert tag(None, None) == []  # type: ignore[arg-type]


def test_no_duplicate_tickers():
    from services.news_pipeline.ticker_tagger import tag
    out = tag("Infosys, Infosys Ltd, INFY all in one headline", "Infosys again")
    assert out.count("INFY") == 1


def test_aliases_for_supports_query_expansion():
    from services.news_pipeline.ticker_tagger import aliases_for
    al = [a.lower() for a in aliases_for("TCS")]
    assert any("tata consultancy" in a for a in al)
    # unknown ticker degrades to empty, never raises
    assert aliases_for("NOTATICKER") == []


def test_alias_map_loads_and_is_nonempty():
    from services.news_pipeline.ticker_tagger import load_alias_map
    m = load_alias_map()
    assert isinstance(m, dict)
    assert len(m) >= 80  # curated liquid-name coverage
    # every alias maps to an uppercase ticker string
    assert all(isinstance(v, str) and v.isupper() for v in m.values())
