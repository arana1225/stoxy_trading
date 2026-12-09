"""Part 1 Fix 1 (prod path) — shared news search-term builder.

Both retrieval backends must expand a symbol query to the company's aliases so a
name-bodied article matches. This locks the shared term source used by the SQLite
FTS path (_build_news_match) and the Postgres ILIKE path (_pg_search_news).
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_terms_expand_to_aliases_when_tickers_present():
    from services.retrieval.tier2_search import _news_search_terms
    terms = [t.lower() for t in _news_search_terms("any news on TCS", ["TCS"])]
    assert any("tata consultancy" in t for t in terms)
    assert any(t == "tcs" for t in terms)


def test_terms_fall_back_to_query_without_tickers():
    from services.retrieval.tier2_search import _news_search_terms
    assert _news_search_terms("reliance retail", []) == ["reliance retail"]


def test_terms_fall_back_to_query_for_unknown_ticker():
    from services.retrieval.tier2_search import _news_search_terms
    assert _news_search_terms("news on ZZZZ", ["ZZZZ"]) == ["news on ZZZZ"]
