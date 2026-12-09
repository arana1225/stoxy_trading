"""Wave 0B.W3 — DocChunk pgvector ORM model CRUD (Postgres) + fallback parity.

TDD RED phase: these tests fail before DocChunk is defined.
They run against the current DATABASE_URL backend; on SQLite they skip the
vector-specific assertions (SQLite has no pgvector).
"""
from __future__ import annotations

import uuid
import os

import pytest

from services.db.session import SessionLocal, DATABASE_URL
from services.db.models import _EMBEDDING_DIM

_IS_POSTGRES = DATABASE_URL.startswith("postgresql")


# ---------------------------------------------------------------------------
# Basic CRUD
# ---------------------------------------------------------------------------

def test_doc_chunk_insert_and_read():
    """Insert a DocChunk row and read it back by PK."""
    from services.db.models import DocChunk

    doc_id = uuid.uuid4()
    chunk_id = uuid.uuid4()
    db = SessionLocal()
    try:
        db.add(DocChunk(
            id=chunk_id,
            doc_id=doc_id,
            ticker="RELIANCE",
            doc_type="news",
            source_id="moneycontrol",
            chunk_index=0,
            chunk_text="Reliance Q4 net profit rose 15% YoY to ₹21,342 crore.",
        ))
        db.commit()
        row = db.get(DocChunk, chunk_id)
        assert row is not None
        assert row.ticker == "RELIANCE"
        assert row.doc_type == "news"
        assert row.chunk_index == 0
        assert "21,342" in row.chunk_text
    finally:
        db.query(DocChunk).filter_by(id=chunk_id).delete()
        db.commit()
        db.close()


def test_doc_chunk_nullable_fields_are_optional():
    """ticker, source_url, published_at, event_type, sectors, embedding, metadata are nullable."""
    from services.db.models import DocChunk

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
            chunk_text="EBITDA is earnings before interest, taxes, depreciation, and amortisation.",
        ))
        db.commit()
        row = db.get(DocChunk, chunk_id)
        assert row is not None
        assert row.ticker is None
        assert row.embedding is None
        assert row.metadata_ is None
    finally:
        db.query(DocChunk).filter_by(id=chunk_id).delete()
        db.commit()
        db.close()


def test_doc_chunk_filter_by_ticker_and_doc_type():
    """Filter DocChunk rows by ticker + doc_type."""
    from services.db.models import DocChunk

    doc_id = uuid.uuid4()
    ids = [uuid.uuid4() for _ in range(3)]
    db = SessionLocal()
    try:
        for i, cid in enumerate(ids):
            db.add(DocChunk(
                id=cid,
                doc_id=doc_id,
                ticker="HDFCBANK",
                doc_type="filing",
                source_id="nse_announcement",
                chunk_index=i,
                chunk_text=f"HDFC Bank filing chunk {i}.",
            ))
        db.commit()
        rows = db.query(DocChunk).filter_by(ticker="HDFCBANK", doc_type="filing").all()
        assert len(rows) >= 3
    finally:
        for cid in ids:
            db.query(DocChunk).filter_by(id=cid).delete()
        db.commit()
        db.close()


# ---------------------------------------------------------------------------
# Vector column (Postgres only)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not _IS_POSTGRES, reason="pgvector only runs on Postgres")
def test_doc_chunk_stores_and_retrieves_embedding():
    """Store a _EMBEDDING_DIM-dim embedding and read it back (Postgres + pgvector)."""
    from services.db.models import DocChunk

    embedding = [float(i % 10) / 10.0 for i in range(_EMBEDDING_DIM)]
    chunk_id = uuid.uuid4()
    db = SessionLocal()
    try:
        db.add(DocChunk(
            id=chunk_id,
            doc_id=uuid.uuid4(),
            ticker="TCS",
            doc_type="news",
            source_id="economictimes",
            chunk_index=0,
            chunk_text="TCS revenue guidance for FY26.",
            embedding=embedding,
        ))
        db.commit()
        row = db.get(DocChunk, chunk_id)
        assert row is not None
        assert row.embedding is not None
        assert len(row.embedding) == _EMBEDDING_DIM
        assert abs(row.embedding[0] - 0.0) < 1e-5
        assert abs(row.embedding[1] - 0.1) < 1e-5
    finally:
        db.query(DocChunk).filter_by(id=chunk_id).delete()
        db.commit()
        db.close()


@pytest.mark.skipif(not _IS_POSTGRES, reason="pgvector cosine similarity only on Postgres")
def test_doc_chunk_cosine_similarity_query():
    """Nearest-neighbour cosine query returns the closest chunk first."""
    from services.db.models import DocChunk
    from sqlalchemy import text

    # Two embeddings: identical vs orthogonal to the query
    identical = [1.0] + [0.0] * (_EMBEDDING_DIM - 1)
    orthogonal = [0.0, 1.0] + [0.0] * (_EMBEDDING_DIM - 2)
    query_vec = [1.0] + [0.0] * (_EMBEDDING_DIM - 1)

    ids = [uuid.uuid4(), uuid.uuid4()]
    db = SessionLocal()
    try:
        db.add(DocChunk(
            id=ids[0], doc_id=uuid.uuid4(), ticker="INFY",
            doc_type="news", source_id="test", chunk_index=0,
            chunk_text="identical direction", embedding=identical,
        ))
        db.add(DocChunk(
            id=ids[1], doc_id=uuid.uuid4(), ticker="INFY",
            doc_type="news", source_id="test", chunk_index=1,
            chunk_text="orthogonal direction", embedding=orthogonal,
        ))
        db.commit()

        # Use pgvector <=> (cosine distance) operator via raw SQL.
        # CAST(:qv AS vector) is more portable than :qv::vector with psycopg3.
        vec_literal = "[" + ",".join(str(v) for v in query_vec) + "]"
        rows = db.execute(
            text(
                "SELECT id, chunk_text, "
                "(embedding <=> CAST(:qv AS vector)) AS dist "
                "FROM doc_chunks "
                "WHERE id = CAST(:id0 AS uuid) OR id = CAST(:id1 AS uuid) "
                "ORDER BY dist LIMIT 2"
            ),
            {"qv": vec_literal, "id0": str(ids[0]), "id1": str(ids[1])},
        ).fetchall()
        assert len(rows) == 2
        assert str(rows[0].id) == str(ids[0]), "identical-direction chunk must rank first"
    except Exception:
        db.rollback()
        raise
    finally:
        try:
            for cid in ids:
                db.query(DocChunk).filter_by(id=cid).delete()
            db.commit()
        except Exception:
            db.rollback()
        db.close()
