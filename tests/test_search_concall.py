"""Part 2 Stage C — search_concall retrieval over doc_chunks(doc_type='concall').

Concall transcripts live only in doc_chunks (no FTS5 table), so retrieval goes
through the DocChunk ORM and works on both SQLite (dev) and Postgres (prod).
Locks: filters to doc_type='concall' + ticker, matches the query in chunk_text,
and never leaks other doc types or other tickers.
"""
from __future__ import annotations

import uuid

import pytest

pytestmark = [pytest.mark.integration]


@pytest.fixture
def concall_rows():
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    ids = []
    db = SessionLocal()
    try:
        rows = [
            ("TCS", "concall", "TCS guided 26-28% EBIT margin for FY25, citing strong deal pipeline."),
            ("TCS", "concall", "Management said attrition continued to moderate this quarter."),
            ("INFY", "concall", "Infosys raised FY25 revenue growth guidance on large deal wins."),
            ("TCS", "news", "TCS share price rose 2% in trade today."),  # wrong doc_type
        ]
        for i, (tic, dtype, text) in enumerate(rows):
            cid = uuid.uuid4()
            ids.append(cid)
            db.add(DocChunk(
                id=cid, doc_id=uuid.uuid4(), ticker=tic, doc_type=dtype,
                source_id=f"test-concall-{i}", chunk_index=0,
                title=f"{tic} call", chunk_text=text,
            ))
        db.commit()
        yield
    finally:
        for cid in ids:
            db.query(DocChunk).filter_by(id=cid).delete()
        db.commit()
        db.close()


def test_search_concall_filters_ticker_and_doctype(concall_rows):
    from services.retrieval.tier2_search import search_concall
    out = search_concall("margin", ticker="TCS")
    texts = " ".join(c["excerpt"] for c in out)
    assert "26-28% EBIT margin" in texts
    # never the news row, never INFY
    assert all(c["_source_table"] == "doc_chunks" for c in out)
    assert "share price rose" not in texts
    assert "Infosys" not in texts


def test_search_concall_scopes_to_requested_ticker(concall_rows):
    from services.retrieval.tier2_search import search_concall
    out = search_concall("guidance", ticker="INFY")
    joined = " ".join(c["excerpt"] for c in out)
    assert "Infosys raised FY25" in joined
    assert "TCS guided" not in joined


def test_search_concall_empty_for_unknown_ticker(concall_rows):
    from services.retrieval.tier2_search import search_concall
    assert search_concall("margin", ticker="NOSUCH") == []


def test_search_concall_matches_multiword_query(concall_rows):
    """A multi-word query must OR its content words — 'margin guidance' should find
    the EBIT-margin chunk even though that exact phrase never appears verbatim."""
    from services.retrieval.tier2_search import search_concall
    out = search_concall("margin guidance", ticker="TCS")
    joined = " ".join(c["excerpt"] for c in out)
    assert "26-28% EBIT margin" in joined
