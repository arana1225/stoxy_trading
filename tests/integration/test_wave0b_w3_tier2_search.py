"""Wave 0B.W3 — characterization tests for tier2_search.

These lock the observable contract of search_news, search_filings, and
lookup_definition before and after the pgvector strangler refactor:
  - On SQLite: FTS5 path (empty tables → empty results, not an exception).
  - On Postgres with doc_chunks: pgvector path returns rows from doc_chunks.
  - Fallback: if doc_chunks table is absent, pgvector path returns [].

Public API signatures and error-handling semantics must survive the refactor.
"""
from __future__ import annotations

import uuid
import pytest

from services.db.session import DATABASE_URL

_IS_POSTGRES = DATABASE_URL.startswith("postgresql")


# ---------------------------------------------------------------------------
# Contract: functions always return lists (never raise, never return None)
# ---------------------------------------------------------------------------

def test_search_news_returns_list_not_exception():
    """search_news always returns a list even if the table is empty or missing."""
    from services.retrieval.tier2_search import search_news
    result = search_news("quarterly results HDFC")
    assert isinstance(result, list)


def test_search_filings_returns_list_not_exception():
    """search_filings always returns a list even for an unknown ticker."""
    from services.retrieval.tier2_search import search_filings
    result = search_filings("Q4 earnings", ticker="UNKNOWNTICKER")
    assert isinstance(result, list)


def test_lookup_definition_returns_list_not_exception():
    """lookup_definition always returns a list even for a made-up term."""
    from services.retrieval.tier2_search import lookup_definition
    result = lookup_definition("xyzzy_not_a_real_term_12345")
    assert isinstance(result, list)


# ---------------------------------------------------------------------------
# Contract: result dicts always have the expected keys when non-empty
# ---------------------------------------------------------------------------

_REQUIRED_NEWS_KEYS = {"chunk_id", "_source_table"}
_REQUIRED_FILING_KEYS = {"chunk_id", "_source_table"}
_REQUIRED_DEFINITION_KEYS = {"chunk_id", "_source_table"}


def test_search_news_result_has_required_keys_if_non_empty():
    """When search_news returns rows, each has at minimum chunk_id + _source_table."""
    from services.retrieval.tier2_search import search_news
    results = search_news("Reliance quarterly profit")
    for row in results:
        assert _REQUIRED_NEWS_KEYS.issubset(row.keys()), (
            f"search_news row missing keys: {_REQUIRED_NEWS_KEYS - row.keys()}"
        )


def test_search_filings_result_has_required_keys_if_non_empty():
    from services.retrieval.tier2_search import search_filings
    results = search_filings("earnings result", ticker="RELIANCE")
    for row in results:
        assert _REQUIRED_FILING_KEYS.issubset(row.keys())


def test_lookup_definition_result_has_required_keys_if_non_empty():
    from services.retrieval.tier2_search import lookup_definition
    results = lookup_definition("P/E ratio")
    for row in results:
        assert _REQUIRED_DEFINITION_KEYS.issubset(row.keys())


# ---------------------------------------------------------------------------
# Postgres path: doc_chunks inserted are returned by search_news
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not _IS_POSTGRES, reason="pgvector path only on Postgres")
def test_search_news_finds_doc_chunk_by_keyword(monkeypatch):
    """On Postgres, search_news returns a DocChunk row matching the query keyword."""
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    from services.retrieval.tier2_search import search_news

    ticker = "ICICIBANK"
    unique_phrase = f"unique-test-phrase-{uuid.uuid4().hex[:8]}"
    chunk_id = uuid.uuid4()
    db = SessionLocal()
    try:
        db.add(DocChunk(
            id=chunk_id,
            doc_id=uuid.uuid4(),
            ticker=ticker,
            doc_type="news",
            source_id="test_source",
            chunk_index=0,
            chunk_text=f"ICICI Bank results. {unique_phrase}.",
            safety_class="clean",
        ))
        db.commit()

        results = search_news(unique_phrase, tickers=[ticker])
        chunk_ids = [str(r.get("chunk_id")) for r in results]
        assert str(chunk_id) in chunk_ids, (
            f"Expected chunk {chunk_id} in results; got {chunk_ids}"
        )
    finally:
        db.query(DocChunk).filter_by(id=chunk_id).delete()
        db.commit()
        db.close()


@pytest.mark.skipif(not _IS_POSTGRES, reason="pgvector path only on Postgres")
def test_search_filings_finds_doc_chunk_for_ticker(monkeypatch):
    """On Postgres, search_filings returns DocChunk rows for the given ticker."""
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    from services.retrieval.tier2_search import search_filings

    ticker = "HDFCBANK"
    unique_phrase = f"filing-test-{uuid.uuid4().hex[:8]}"
    chunk_id = uuid.uuid4()
    db = SessionLocal()
    try:
        db.add(DocChunk(
            id=chunk_id,
            doc_id=uuid.uuid4(),
            ticker=ticker,
            doc_type="filing",
            source_id="nse_announcement",
            chunk_index=0,
            chunk_text=f"HDFC Bank board meeting outcome. {unique_phrase}.",
            safety_class="clean",
        ))
        db.commit()

        results = search_filings(unique_phrase, ticker=ticker)
        chunk_ids = [str(r.get("chunk_id")) for r in results]
        assert str(chunk_id) in chunk_ids, (
            f"Expected chunk {chunk_id} in filings results; got {chunk_ids}"
        )
    finally:
        db.query(DocChunk).filter_by(id=chunk_id).delete()
        db.commit()
        db.close()


@pytest.mark.skipif(not _IS_POSTGRES, reason="pgvector path only on Postgres")
def test_lookup_definition_finds_doc_chunk(monkeypatch):
    """On Postgres, lookup_definition returns DocChunk rows for definition doc_type."""
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    from services.retrieval.tier2_search import lookup_definition

    unique_term = f"testterm{uuid.uuid4().hex[:8]}"
    chunk_id = uuid.uuid4()
    db = SessionLocal()
    try:
        db.add(DocChunk(
            id=chunk_id,
            doc_id=uuid.uuid4(),
            ticker=None,
            doc_type="definition",
            source_id="stoxy_glossary",
            chunk_index=0,
            chunk_text=f"{unique_term}: a financial concept used in test.",
            safety_class="clean",
        ))
        db.commit()

        results = lookup_definition(unique_term)
        chunk_ids = [str(r.get("chunk_id")) for r in results]
        assert str(chunk_id) in chunk_ids, (
            f"Expected chunk {chunk_id} in definition results; got {chunk_ids}"
        )
    finally:
        db.query(DocChunk).filter_by(id=chunk_id).delete()
        db.commit()
        db.close()
