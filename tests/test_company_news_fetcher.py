"""Part 1 Fix 2 — per-company news supply via Finnhub company-news.

The current RSS feeds are market-level, so most ingested stories are macro and
untaggable (Fix 1 can only tag what arrives). Finnhub's company-news endpoint
adds single-stock stories for the symbols users actually follow, raising the
taggable supply. This locks fetch_company_news's shape and graceful degradation.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_no_api_key_returns_empty():
    from services.news_pipeline.yfinance_fetcher import fetch_company_news
    assert fetch_company_news("RELIANCE", "") == []


def test_parses_company_news(monkeypatch):
    import requests
    from services.news_pipeline import yfinance_fetcher as yf

    class _Resp:
        def raise_for_status(self): pass
        def json(self):
            return [
                {"headline": "Reliance Q1 net profit rises 12%",
                 "summary": "RIL reported higher refining margins.",
                 "url": "https://example.com/a", "datetime": 1_700_000_000,
                 "source": "Reuters", "related": "RELIANCE.NS"},
                {"headline": "", "summary": "no title -> skipped", "datetime": 1_700_000_001},
            ]

    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp())
    out = yf.fetch_company_news("RELIANCE", "fake-key", since_days=7)
    assert len(out) == 1                      # blank-title row dropped
    item = out[0]
    assert item["tickers"] == ["RELIANCE"]    # tagged to the symbol
    assert item["title"].startswith("Reliance Q1")
    assert item["published_at"].startswith("20")   # ISO
    assert item["source_id"] == "finnhub_company"
    assert len(item["excerpt"]) <= 500


def test_degrades_on_error(monkeypatch):
    import requests
    from services.news_pipeline import yfinance_fetcher as yf

    def _boom(*a, **k):
        raise RuntimeError("network down")

    monkeypatch.setattr(requests, "get", _boom)
    assert yf.fetch_company_news("TCS", "fake-key") == []
