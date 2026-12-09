"""Part 1 Fix 1 (retrieval side) — search_news must use the tickers argument.

Verified gap: _fts5_search_news ignored the `tickers` param entirely and the
`tickers` column is UNINDEXED, so a tagged "TCS" article never surfaced for a "TCS"
query — full-text MATCH on title/excerpt can't match the token "TCS" inside the
words "Tata Consultancy". So tagging alone was a no-op for the production chat.

This locks two retrieval behaviours when tickers are supplied:
  1. Query expansion: the company's aliases are OR'd into the FTS match, so a
     name-bodied article ("Tata Consultancy Services …") is found for a TCS query.
  2. Tag fallback: rows tagged with the symbol but whose text has no alias
     (e.g. NSE/yfinance-tagged) are still returned via a tickers-LIKE branch.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

pytestmark = [pytest.mark.unit]


def _make_db(path):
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
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        ("A", "Tata Consultancy Services bags $1bn deal", "", '[]'),          # name in title, untagged
        ("B", "IT sector Q1 earnings preview", "outlook cautious", '["TCS"]'),  # tagged, no alias in text
        ("C", "Reliance Industries retail demerger plan", "", '["RELIANCE"]'),  # unrelated
    ]
    for rid, title, excerpt, tickers in rows:
        conn.execute(
            "INSERT INTO news_items (id, source_id, source_url, published_at, "
            "retrieved_at, title, excerpt, tickers, sectors, event_type, safety_class) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (rid, "test", "", now, now, title, excerpt, tickers, "[]", "general", "clean"),
        )
    conn.commit()
    conn.close()


@pytest.fixture
def patched_db(tmp_path, monkeypatch):
    db = tmp_path / "news.db"
    _make_db(db)
    import services.retrieval.tier2_search as t2
    monkeypatch.setattr(t2, "_DB_PATH", db)
    monkeypatch.setattr(t2, "_IS_POSTGRES", False)
    return t2


def test_query_expansion_finds_name_bodied_article(patched_db):
    out = patched_db.search_news("TCS latest news", ["TCS"], since_hours=72)
    ids = {r["chunk_id"] for r in out}
    assert "A" in ids   # "Tata Consultancy Services …" found via alias expansion


def test_tag_fallback_finds_symbol_tagged_article(patched_db):
    out = patched_db.search_news("TCS latest news", ["TCS"], since_hours=72)
    ids = {r["chunk_id"] for r in out}
    assert "B" in ids   # tagged ["TCS"] but no alias text → tickers-LIKE branch


def test_does_not_return_unrelated_symbol(patched_db):
    out = patched_db.search_news("TCS latest news", ["TCS"], since_hours=72)
    ids = {r["chunk_id"] for r in out}
    assert "C" not in ids


def test_no_tickers_keeps_plain_fulltext(patched_db):
    out = patched_db.search_news("Reliance", [], since_hours=72)
    ids = {r["chunk_id"] for r in out}
    assert "C" in ids
