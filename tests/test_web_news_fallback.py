"""Part 1 Fix 3 — deterministic web_search fallback for news intent + empty store.

When a covered symbol's news query returns nothing from the local store, the
orchestrator (not the LLM) fires web_search, sanitises + persists the results into
news_items (tagged to the symbol, deduped) and uses them. Persistence IS the daily
cache: same-day repeats hit FTS, and a per-day guard avoids re-calling on empty.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

pytestmark = [pytest.mark.unit]


def _news_db(path):
    conn = sqlite3.connect(str(path))
    conn.execute(
        """
        CREATE VIRTUAL TABLE news_items USING fts5(
            id UNINDEXED, source_id UNINDEXED, source_url UNINDEXED,
            published_at UNINDEXED, retrieved_at UNINDEXED,
            title, excerpt, tickers UNINDEXED, sectors UNINDEXED,
            event_type UNINDEXED, safety_class UNINDEXED,
            tokenize='porter unicode61'
        )
        """
    )
    conn.commit()
    conn.close()


@pytest.fixture
def wired(tmp_path, monkeypatch):
    db = tmp_path / "news.db"
    _news_db(db)
    import services.news_pipeline.daily_poller as dp
    monkeypatch.setattr(dp, "_DB_PATH", db)
    import services.assistant.orchestrator as orch
    orch._WEB_FALLBACK_TRIED.clear()  # reset per-day guard
    return orch, dp, db


def _fake_result(available, results):
    from services.retrieval.tier3_websearch import WebSearchResult
    return WebSearchResult(available=available, query="q", results=results)


def test_fallback_persists_and_tags_web_results(wired, monkeypatch):
    orch, dp, db = wired
    import services.retrieval.tier3_websearch as t3
    monkeypatch.setattr(
        t3, "web_search",
        lambda *a, **k: _fake_result(True, [
            {"title": "Infosys wins $2bn deal", "excerpt": "Large outsourcing win.",
             "source_url": "https://x.com/a", "published_at": "2026-06-22"},
        ]),
    )
    out = orch._web_news_fallback("Infosys latest news", ["INFY"], "user1")
    assert len(out) == 1
    assert "INFY" in out[0]["tickers"]

    conn = sqlite3.connect(str(db))
    rows = conn.execute("SELECT title, tickers FROM news_items").fetchall()
    conn.close()
    assert len(rows) == 1
    assert "INFY" in rows[0][1]


def test_fallback_noop_when_websearch_unavailable(wired, monkeypatch):
    orch, dp, db = wired
    import services.retrieval.tier3_websearch as t3
    monkeypatch.setattr(t3, "web_search", lambda *a, **k: _fake_result(False, []))
    out = orch._web_news_fallback("Infosys news", ["INFY"], "user1")
    assert out == []
    conn = sqlite3.connect(str(db))
    n = conn.execute("SELECT count(*) FROM news_items").fetchone()[0]
    conn.close()
    assert n == 0


def test_per_day_guard_blocks_repeat(wired, monkeypatch):
    orch, dp, db = wired
    calls = {"n": 0}
    import services.retrieval.tier3_websearch as t3

    def _counting(*a, **k):
        calls["n"] += 1
        return _fake_result(True, [{"title": "Infosys news today", "excerpt": "x",
                                    "source_url": "", "published_at": "2026-06-22"}])

    monkeypatch.setattr(t3, "web_search", _counting)
    orch._web_news_fallback("Infosys news", ["INFY"], "user1")
    orch._web_news_fallback("Infosys news", ["INFY"], "user1")
    assert calls["n"] == 1  # second call short-circuited by the per-day guard


def test_fans_out_one_search_per_symbol(wired, monkeypatch):
    """Caveat 2: a multi-stock news query runs a grounded search PER symbol so each
    stock is covered (not 'found one, missed the other')."""
    orch, dp, db = wired
    import services.retrieval.tier3_websearch as t3
    seen = []

    def _per_symbol(user_id, query, max_results=5):
        seen.append(query)
        sym = "RELIANCE" if "RELIANCE" in query else "INFY"
        return _fake_result(True, [{"title": f"{sym} news headline", "excerpt": "x",
                                    "source_url": "", "published_at": "2026-06-22"}])

    monkeypatch.setattr(t3, "web_search", _per_symbol)
    out = orch._web_news_fallback("which has more positive news", ["RELIANCE", "INFY"], "user1")
    tags = {t for c in out for t in c["tickers"]}
    assert "RELIANCE" in tags and "INFY" in tags
    assert len(seen) == 2  # one grounded search per symbol


def test_fires_for_sector_query_without_ticker(wired, monkeypatch):
    """Caveat 3: sector/market news (no ticker) still triggers a grounded search."""
    orch, dp, db = wired
    import services.retrieval.tier3_websearch as t3
    monkeypatch.setattr(
        t3, "web_search",
        lambda u, q, max_results=5: _fake_result(True, [
            {"title": "IT sector slumps on Accenture outlook", "excerpt": "x",
             "source_url": "", "published_at": "2026-06-22"}]),
    )
    out = orch._web_news_fallback("news explaining IT sector weakness", [], "user1")
    assert len(out) >= 1
    # sector/general results are cache-only, not persisted to the store (no scope)
    conn = sqlite3.connect(str(db))
    n = conn.execute("SELECT count(*) FROM news_items").fetchone()[0]
    conn.close()
    assert n == 0
