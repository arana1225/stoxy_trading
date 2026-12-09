"""News retrieval disconnect (retest) — router must resolve company NAMES to tickers.

Verified root cause: classify_intent extracted tickers by SYMBOL token only, so
"Any recent news on Infosys?" → tickers=[] (Infosys != INFY), and the whole
ticker-aware retrieval + web fallback chain never engaged. Names that happen to
equal their symbol ("Reliance") worked by luck. This locks name resolution via the
shared company alias map.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_company_name_resolves_to_ticker():
    from services.retrieval.router import classify_intent
    assert "INFY" in classify_intent("Any recent news on Infosys?").tickers
    assert "BHARTIARTL" in classify_intent("News on Bharti Airtel?").tickers
    assert "TCS" in classify_intent("What did Tata Consultancy say?").tickers


def test_symbol_still_resolves():
    from services.retrieval.router import classify_intent
    assert "INFY" in classify_intent("news on INFY").tickers


def test_generic_macro_query_has_no_ticker():
    from services.retrieval.router import classify_intent
    assert classify_intent("US minimum wage debate").tickers == []
