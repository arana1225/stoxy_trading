"""B06/B07/B01 — news/filings FTS5 store fix.

Two bugs made Stoxy unable to answer "why is X moving" / "news on X":
  1. news_items/filings were contentless FTS5 (content='') → title/excerpt/
     published_at returned NULL on SELECT (migration 0020 fixes this, mirroring
     the 0018 definitions fix).
  2. The poller stored RFC-822 / NSE date strings; Tier-2 retrieval filters
     `published_at >= since` as a STRING compare, so those rows fell outside every
     window. _to_iso normalises to ISO UTC.

This locks both: dates normalise, and a row inserted into a STANDARD (non-
contentless) FTS5 table is retrievable within its window via the same query shape
Tier-2 uses.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from services.news_pipeline.daily_poller import _to_iso, _insert_news_item

pytestmark = [pytest.mark.unit]


def test_to_iso_parses_rfc822_rss_date():
    out = _to_iso("Mon, 16 Jun 2026 10:30:00 +0530")
    assert out.startswith("2026-06-16T05:00:00")   # +05:30 → UTC
    assert out.endswith("+00:00")


def test_to_iso_parses_nse_style_date():
    assert _to_iso("16-Jun-2026").startswith("2026-06-16T00:00:00")


def test_to_iso_passes_through_iso():
    iso = "2026-06-20T09:15:00+00:00"
    assert _to_iso(iso).startswith("2026-06-20T09:15:00")


def test_to_iso_unparseable_uses_fallback():
    fb = "2026-06-21T12:00:00+00:00"
    assert _to_iso("garbage-not-a-date", fb) == fb
    assert _to_iso("", fb) == fb


def _standard_fts5_news(conn: sqlite3.Connection):
    """The migration-0020 schema (standard FTS5, content stored inline)."""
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


def test_inserted_news_is_retrievable_within_window():
    """End-to-end: insert with an RFC-822 date, then retrieve via the Tier-2 query
    shape (MATCH + published_at >= since). Fails on the OLD contentless schema (NULL
    columns) and on un-normalised dates (window excludes the row)."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _standard_fts5_news(conn)

    now = datetime.now(timezone.utc)
    recent_rfc822 = (now - timedelta(hours=3)).strftime("%a, %d %b %Y %H:%M:%S +0000")
    item = {
        "id": "abc123", "source_id": "moneycontrol_markets",
        "source_url": "https://example.com/x", "published_at": recent_rfc822,
        "retrieved_at": now.isoformat(), "title": "Reliance jumps on Jio IPO buzz",
        "excerpt": "Shares of Reliance rose after...", "tickers": ["RELIANCE"],
        "sectors": [], "event_type": "general", "safety_class": "clean",
    }
    _insert_news_item(conn, item)
    conn.commit()

    since = (now - timedelta(hours=48)).isoformat()
    rows = conn.execute(
        """
        SELECT title, published_at, source_url FROM news_items
        WHERE news_items MATCH ? AND published_at >= ?
          AND safety_class IN ('clean','suspicious')
        ORDER BY rank LIMIT 5
        """,
        ("reliance", since),
    ).fetchall()
    conn.close()

    assert len(rows) == 1
    assert rows[0]["title"] == "Reliance jumps on Jio IPO buzz"   # retrievable (not NULL)
    assert rows[0]["published_at"].endswith("+00:00")             # normalised to ISO
    assert rows[0]["published_at"] >= since                       # inside the window
