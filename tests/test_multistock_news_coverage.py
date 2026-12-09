"""Caveat 2 (full fix) — multi-stock news must cover EACH symbol.

R12 ("which has more positive news, Reliance or Infosys?") found Infosys news but
missed Reliance, because the web fallback only fired when the WHOLE local result was
empty — partial local coverage (Infosys yes, Reliance no) skipped it. Now a multi-
ticker news query web-fills the symbols with no local news, per symbol.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_multistock_news_web_fills_missing_symbol(monkeypatch):
    import services.assistant.orchestrator as orch
    import services.retrieval.tier2_search as t2

    # Local store: Infosys has news, Reliance has none.
    def fake_search_news(query, tickers=None, since_hours=48):
        tickers = [t.upper() for t in (tickers or [])]
        if "INFY" in tickers:
            return [{"chunk_id": "i1", "title": "Infosys wins deal",
                     "excerpt": "x", "tickers": ["INFY"], "published_at": "2026-06-25",
                     "source_id": "s", "_source_table": "news_items"}]
        return []

    monkeypatch.setattr(t2, "search_news", fake_search_news)

    called_with = {}

    def spy_fallback(query, tickers, user_id):
        called_with["tickers"] = list(tickers)
        return [{"chunk_id": "r1", "title": "Reliance Jio IPO",
                 "excerpt": "y", "tickers": ["RELIANCE"], "published_at": "2026-06-25",
                 "source_id": "web_grounded", "_source_table": "web"}]

    monkeypatch.setattr(orch, "_web_news_fallback", spy_fallback)

    _, chunks, intent = orch._build_retrieval_context(
        "any recent news on Reliance and Infosys", [], user_id="u1"
    )
    assert intent == "news_query"
    covered = {t.upper() for c in chunks for t in (c.get("tickers") or [])}
    assert "INFY" in covered and "RELIANCE" in covered   # both stocks covered
    assert called_with.get("tickers") == ["RELIANCE"]     # web-filled only the missing one


def test_multistock_no_web_when_all_covered_locally(monkeypatch):
    import services.assistant.orchestrator as orch
    import services.retrieval.tier2_search as t2

    def fake_search_news(query, tickers=None, since_hours=48):
        return [
            {"chunk_id": "i1", "title": "Infosys news", "excerpt": "x", "tickers": ["INFY"],
             "published_at": "2026-06-25", "source_id": "s", "_source_table": "news_items"},
            {"chunk_id": "r1", "title": "Reliance news", "excerpt": "y", "tickers": ["RELIANCE"],
             "published_at": "2026-06-25", "source_id": "s", "_source_table": "news_items"},
        ]

    monkeypatch.setattr(t2, "search_news", fake_search_news)
    fired = {"n": 0}
    monkeypatch.setattr(orch, "_web_news_fallback",
                        lambda q, t, u: fired.__setitem__("n", fired["n"] + 1) or [])

    orch._build_retrieval_context("news on Reliance and Infosys", [], user_id="u1")
    assert fired["n"] == 0  # both covered locally → no web spend
