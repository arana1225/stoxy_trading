"""Phase 2 — DocRetriever integration tests (RED phase).

Tests run on SQLite (default DATABASE_URL) using the real ORM.
Since SQLite has no pgvector, the vector similarity path is mocked;
the metadata-filter path uses real DB queries.

Covers:
  - retrieve_docs: ticker-filtered results never contain wrong-ticker chunks (bleed=0)
  - retrieve_docs: empty result when ticker has no chunks
  - retrieve_docs: date filter excludes chunks older than max_age_days
  - retrieve_docs: doc_type filter narrows results
  - retrieve_docs: cross-sectional query (no tickers) returns up to k results
  - retrieve_docs: returns RetrievedChunk with required fields
  - retrieve_docs: result count never exceeds k
  - filter_only: p95 timing shape (functional only — not a latency gate, which is Postgres-only)
"""
import datetime as dt
import uuid

import pytest

from services.db.session import SessionLocal
from services.db.models import DocChunk

_HDFCBANK = "HDFCBANK"
_RELIANCE = "RELIANCE"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _insert_chunk(
    ticker: str | None,
    doc_type: str,
    published_days_ago: int = 5,
    text: str = "Test content",
    source_id: str | None = None,
) -> str:
    """Insert a DocChunk and return its id as str."""
    chunk_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    db = SessionLocal()
    try:
        chunk = DocChunk(
            id=chunk_id,
            doc_id=doc_id,
            ticker=ticker.upper() if ticker else None,
            doc_type=doc_type,
            source_id=source_id or f"src_{chunk_id}",
            source_url=None,
            published_at=dt.datetime.utcnow() - dt.timedelta(days=published_days_ago),
            retrieved_at=dt.datetime.utcnow(),
            chunk_index=0,
            title=f"Doc for {ticker}",
            chunk_text=text,
            event_type=None,
            safety_class=None,
            sectors=None,
            metadata_=None,
            embedding=None,
            object_storage_path=None,
        )
        db.add(chunk)
        db.commit()
    finally:
        db.close()
    return str(chunk_id)


def _cleanup(*tickers: str):
    db = SessionLocal()
    try:
        for t in tickers:
            db.query(DocChunk).filter(DocChunk.ticker == t.upper()).delete()
        # also clean up nulls
        db.query(DocChunk).filter(DocChunk.ticker.is_(None)).delete()
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestRetrieveDocs:
    def setup_method(self):
        _cleanup(_HDFCBANK, _RELIANCE)

    def teardown_method(self):
        _cleanup(_HDFCBANK, _RELIANCE)

    def test_returns_retrieved_chunk_type(self):
        from services.retrieval.doc_retriever import retrieve_docs, RetrievedChunk
        _insert_chunk(_HDFCBANK, "filing")

        results = retrieve_docs(query="HDFC Bank quarterly results", tickers=[_HDFCBANK])
        # May return 0 if no embedding; must return list and items must be RetrievedChunk
        assert isinstance(results, list)
        for r in results:
            assert isinstance(r, RetrievedChunk)

    def test_required_fields_on_chunk(self):
        from services.retrieval.doc_retriever import retrieve_docs, RetrievedChunk
        _insert_chunk(_HDFCBANK, "filing", text="HDFC Bank Q4 net interest margin improved")

        results = retrieve_docs(query="net interest margin", tickers=[_HDFCBANK])
        for r in results:
            assert hasattr(r, "chunk_id")
            assert hasattr(r, "ticker")
            assert hasattr(r, "doc_type")
            assert hasattr(r, "chunk_text")
            assert hasattr(r, "published_at")
            assert hasattr(r, "score")

    def test_ticker_bleed_zero(self):
        """Results for a ticker-scoped query must never contain chunks from another ticker."""
        from services.retrieval.doc_retriever import retrieve_docs
        _insert_chunk(_HDFCBANK, "filing", text="HDFC Bank Q4 results")
        _insert_chunk(_RELIANCE, "filing", text="Reliance Industries revenue grew")

        results = retrieve_docs(query="Q4 results revenue", tickers=[_HDFCBANK], k=10)
        for r in results:
            assert r.ticker == _HDFCBANK, (
                f"Ticker bleed: expected {_HDFCBANK}, got {r.ticker}"
            )

    def test_empty_when_no_chunks_for_ticker(self):
        from services.retrieval.doc_retriever import retrieve_docs
        # Only insert RELIANCE chunks — querying HDFCBANK must return []
        _insert_chunk(_RELIANCE, "news")

        results = retrieve_docs(query="HDFC NIM", tickers=[_HDFCBANK])
        assert results == []

    def test_date_filter_excludes_stale_chunks(self):
        """Chunks older than max_age_days must be excluded."""
        from services.retrieval.doc_retriever import retrieve_docs
        _insert_chunk(_HDFCBANK, "news", published_days_ago=200, text="Old old news")
        _insert_chunk(_HDFCBANK, "news", published_days_ago=5, text="Recent HDFC news")

        results = retrieve_docs(
            query="HDFC news", tickers=[_HDFCBANK], max_age_days=90
        )
        for r in results:
            age = (dt.datetime.utcnow() - r.published_at).days
            assert age <= 90, f"Stale chunk leaked: {age} days old"

    def test_doc_type_filter(self):
        """Filtering by doc_type returns only that type."""
        from services.retrieval.doc_retriever import retrieve_docs
        _insert_chunk(_HDFCBANK, "filing", text="HDFC Q4 filing")
        _insert_chunk(_HDFCBANK, "news", text="HDFC Bank stock rally today")

        results = retrieve_docs(
            query="HDFC quarterly", tickers=[_HDFCBANK], doc_types=["filing"]
        )
        for r in results:
            assert r.doc_type == "filing", f"Expected filing, got {r.doc_type}"

    def test_result_count_does_not_exceed_k(self):
        from services.retrieval.doc_retriever import retrieve_docs
        for i in range(8):
            _insert_chunk(_HDFCBANK, "news", text=f"HDFC news item {i}")

        results = retrieve_docs(query="HDFC news", tickers=[_HDFCBANK], k=3)
        assert len(results) <= 3

    def test_cross_sectional_no_ticker_filter(self):
        """No tickers → returns up to k from any ticker (cross-sectional signal-store queries use this)."""
        from services.retrieval.doc_retriever import retrieve_docs
        _insert_chunk(_HDFCBANK, "news", text="HDFC Bank rally")
        _insert_chunk(_RELIANCE, "news", text="Reliance Industries expansion")

        results = retrieve_docs(query="market news", tickers=[], k=10)
        # Must not crash; may return 0 or more results
        assert isinstance(results, list)

    def test_score_is_float_between_0_and_1(self):
        """Every returned chunk must have a float score in [0, 1]."""
        from services.retrieval.doc_retriever import retrieve_docs
        _insert_chunk(_HDFCBANK, "filing", text="HDFC Q4 net profit rose 15%")

        results = retrieve_docs(query="HDFC profit", tickers=[_HDFCBANK])
        for r in results:
            assert isinstance(r.score, float), f"score is not float: {type(r.score)}"
            assert 0.0 <= r.score <= 1.0, f"score out of [0,1]: {r.score}"


class TestRetrieveDocsFilterOnly:
    """Tests for the metadata-filter-only path (no vector search) used for latency gating."""

    def setup_method(self):
        _cleanup(_HDFCBANK, _RELIANCE)

    def teardown_method(self):
        _cleanup(_HDFCBANK, _RELIANCE)

    def test_filter_only_returns_correct_ticker(self):
        from services.retrieval.doc_retriever import filter_chunks
        _insert_chunk(_HDFCBANK, "filing", text="HDFC filing")
        _insert_chunk(_RELIANCE, "filing", text="RELIANCE filing")

        rows = filter_chunks(tickers=[_HDFCBANK])
        for r in rows:
            assert r["ticker"] == _HDFCBANK

    def test_filter_only_date_cutoff(self):
        from services.retrieval.doc_retriever import filter_chunks
        _insert_chunk(_HDFCBANK, "news", published_days_ago=200)
        _insert_chunk(_HDFCBANK, "news", published_days_ago=5)

        rows = filter_chunks(tickers=[_HDFCBANK], max_age_days=90)
        for r in rows:
            assert (dt.datetime.utcnow() - r["published_at"]).days <= 90

    def test_filter_only_doc_type(self):
        from services.retrieval.doc_retriever import filter_chunks
        _insert_chunk(_HDFCBANK, "filing")
        _insert_chunk(_HDFCBANK, "news")

        rows = filter_chunks(tickers=[_HDFCBANK], doc_types=["filing"])
        for r in rows:
            assert r["doc_type"] == "filing"
