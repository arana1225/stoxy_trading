"""Wave 0B.W4 — TDD RED tests for the embeddings + chunking pipeline.

Three units under test:
  1. embed_texts(texts)          — calls Gemini gemini-embedding-001, returns list[list[float]]
  2. chunk_document(text, ...)   — splits raw text into overlapping chunks
  3. chunk_and_upsert(docs)      — chunk → embed → upsert into doc_chunks

Contract:
  - embed_texts returns a list of D-dim float vectors (one per input text).
  - embed_texts returns [] on empty input.
  - embed_texts is import-safe when GEMINI_API_KEY is absent (returns [] gracefully).
  - chunk_document respects chunk_size and overlap_size.
  - chunk_document never produces empty chunks.
  - chunk_and_upsert inserts DocChunk rows with non-null embeddings (Postgres only).
  - chunk_and_upsert is idempotent: re-running with the same source_id + chunk_index
    replaces rather than duplicates.

Note: text-embedding-004 (D=768) is unavailable on v1beta. gemini-embedding-001 (D=3072)
is the GA equivalent used here. EMBEDDING_DIM is imported from the model layer so tests
stay in sync with the schema.
"""
from __future__ import annotations

import uuid

import pytest

from services.db.session import DATABASE_URL
from services.db.models import _EMBEDDING_DIM

_IS_POSTGRES = DATABASE_URL.startswith("postgresql")


# ---------------------------------------------------------------------------
# 1. embed_texts
# ---------------------------------------------------------------------------

def test_embed_texts_module_importable():
    """The embedder module must be importable even with no GEMINI_API_KEY."""
    from services.embedding.gemini_embedder import embed_texts  # noqa: F401


def test_embed_texts_empty_input_returns_empty_list():
    """embed_texts([]) returns [] without error."""
    from services.embedding.gemini_embedder import embed_texts
    result = embed_texts([])
    assert result == []


def test_embed_texts_returns_list_of_lists():
    """embed_texts always returns a list (not None, not an exception)."""
    from services.embedding.gemini_embedder import embed_texts
    result = embed_texts(["hello world"])
    assert isinstance(result, list)


@pytest.mark.skipif(
    not __import__("os").getenv("GEMINI_API_KEY"),
    reason="GEMINI_API_KEY not set — live embedding test skipped",
)
def test_embed_texts_returns_correct_dim_vectors():
    """When GEMINI_API_KEY is present, embed_texts returns _EMBEDDING_DIM-dim vectors."""
    from services.embedding.gemini_embedder import embed_texts
    texts = ["Reliance Q4 net profit rose 15% YoY.", "HDFC Bank NII beat estimates."]
    result = embed_texts(texts)
    assert len(result) == 2, "One embedding per input text"
    for vec in result:
        assert isinstance(vec, list), "Each embedding must be a list"
        assert len(vec) == _EMBEDDING_DIM, f"Expected D={_EMBEDDING_DIM}, got {len(vec)}"
        assert all(isinstance(v, float) for v in vec), "All values must be float"


@pytest.mark.skipif(
    not __import__("os").getenv("GEMINI_API_KEY"),
    reason="GEMINI_API_KEY not set — live embedding test skipped",
)
def test_embed_texts_vectors_have_nonzero_norm():
    """Matryoshka-truncated embeddings are not unit-normalised but must have positive norm.
    pgvector cosine distance (<=> operator) normalises at query time, so this is fine.
    """
    import math
    from services.embedding.gemini_embedder import embed_texts
    result = embed_texts(["NIFTY 50 intraday performance"])
    vec = result[0]
    norm = math.sqrt(sum(v * v for v in vec))
    assert norm > 0.1, f"Expected positive norm, got {norm:.4f}"


# ---------------------------------------------------------------------------
# 2. chunk_document
# ---------------------------------------------------------------------------

def test_chunk_document_module_importable():
    """The chunker module must be importable."""
    from services.embedding.chunker import chunk_document  # noqa: F401


def test_chunk_document_short_text_returns_one_chunk():
    """A text shorter than chunk_size is returned as a single chunk."""
    from services.embedding.chunker import chunk_document
    text = "This is a short document."
    chunks = chunk_document(text, chunk_size=500, overlap=50)
    assert len(chunks) == 1
    assert chunks[0]["text"] == text
    assert chunks[0]["chunk_index"] == 0


def test_chunk_document_long_text_produces_multiple_chunks():
    """A text much longer than chunk_size produces multiple chunks."""
    from services.embedding.chunker import chunk_document
    # 5 × 200 chars — with chunk_size=200 and overlap=50 we expect >1 chunk
    text = ("A" * 180 + " ") * 6
    chunks = chunk_document(text, chunk_size=200, overlap=50)
    assert len(chunks) > 1, f"Expected >1 chunk, got {len(chunks)}"


def test_chunk_document_no_empty_chunks():
    """chunk_document never produces zero-length chunk text."""
    from services.embedding.chunker import chunk_document
    text = "word " * 300
    chunks = chunk_document(text, chunk_size=150, overlap=30)
    for c in chunks:
        assert c["text"].strip(), "Empty chunk text detected"


def test_chunk_document_chunk_indices_sequential():
    """Chunk indices start at 0 and are sequential."""
    from services.embedding.chunker import chunk_document
    text = "sentence. " * 100
    chunks = chunk_document(text, chunk_size=100, overlap=20)
    for i, c in enumerate(chunks):
        assert c["chunk_index"] == i


def test_chunk_document_overlap_text_appears_in_consecutive_chunks():
    """The end of chunk N overlaps with the start of chunk N+1."""
    from services.embedding.chunker import chunk_document
    text = "word" + " word" * 199  # 200 "word"s
    chunks = chunk_document(text, chunk_size=50, overlap=20)
    if len(chunks) < 2:
        pytest.skip("Too short to produce overlap — increase text length")
    # the last 20-char suffix of chunk[0] should appear at the start of chunk[1]
    tail = chunks[0]["text"][-20:]
    head = chunks[1]["text"]
    assert tail in head, "Overlap missing between consecutive chunks"


# ---------------------------------------------------------------------------
# 3. chunk_and_upsert (Postgres only for real DB writes)
# ---------------------------------------------------------------------------

def test_chunk_and_upsert_module_importable():
    """The ingest module must be importable."""
    from services.embedding.ingest import chunk_and_upsert  # noqa: F401


def test_chunk_and_upsert_empty_docs_returns_zero():
    """chunk_and_upsert([]) returns 0 (no rows inserted)."""
    from services.embedding.ingest import chunk_and_upsert
    n = chunk_and_upsert([])
    assert n == 0


@pytest.mark.skipif(not _IS_POSTGRES, reason="doc_chunks only writable on Postgres")
def test_chunk_and_upsert_inserts_doc_chunk_rows(monkeypatch):
    """On Postgres, chunk_and_upsert inserts DocChunk rows for a simple document."""
    import uuid as _uuid
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    from services.embedding.ingest import chunk_and_upsert

    doc_id = _uuid.uuid4()
    unique_source = f"test-source-{_uuid.uuid4().hex[:8]}"
    docs = [
        {
            "doc_id": str(doc_id),
            "ticker": "TESTCO",
            "doc_type": "news",
            "source_id": unique_source,
            "published_at": "2026-01-01T09:00:00Z",
            "title": "Test document headline",
            "text": "Reliance Industries reported strong Q4 results. "
                    "Net profit rose 15 percent. Revenue grew 10 percent.",
        }
    ]

    # Stub embed_texts to avoid real API call
    monkeypatch.setattr(
        "services.embedding.ingest.embed_texts",
        lambda texts: [[0.0] * _EMBEDDING_DIM for _ in texts],
    )

    n = chunk_and_upsert(docs)
    assert n > 0, "Expected at least one chunk inserted"

    db = SessionLocal()
    try:
        rows = db.query(DocChunk).filter_by(source_id=unique_source).all()
        assert len(rows) == n, "Row count mismatch between return value and DB"
        for row in rows:
            assert row.doc_type == "news"
            assert row.ticker == "TESTCO"
            assert row.chunk_text.strip()
    finally:
        db.query(DocChunk).filter_by(source_id=unique_source).delete()
        db.commit()
        db.close()


@pytest.mark.skipif(not _IS_POSTGRES, reason="doc_chunks only writable on Postgres")
def test_chunk_and_upsert_is_idempotent(monkeypatch):
    """Calling chunk_and_upsert twice with the same source_id replaces, not duplicates."""
    import uuid as _uuid
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    from services.embedding.ingest import chunk_and_upsert

    unique_source = f"idem-{_uuid.uuid4().hex[:8]}"
    doc = {
        "doc_id": str(_uuid.uuid4()),
        "ticker": "IDEMTEST",
        "doc_type": "filing",
        "source_id": unique_source,
        "published_at": None,
        "title": "Idempotency test",
        "text": "Some filing content about quarterly results.",
    }

    monkeypatch.setattr(
        "services.embedding.ingest.embed_texts",
        lambda texts: [[0.1] * _EMBEDDING_DIM for _ in texts],
    )

    n1 = chunk_and_upsert([doc])
    n2 = chunk_and_upsert([doc])
    assert n1 == n2, "Second run should produce same chunk count"

    db = SessionLocal()
    try:
        rows = db.query(DocChunk).filter_by(source_id=unique_source).all()
        assert len(rows) == n1, f"Expected {n1} rows, found {len(rows)} (duplicates?)"
    finally:
        db.query(DocChunk).filter_by(source_id=unique_source).delete()
        db.commit()
        db.close()


@pytest.mark.skipif(not _IS_POSTGRES, reason="doc_chunks only writable on Postgres")
def test_chunk_and_upsert_stores_embeddings(monkeypatch):
    """Inserted DocChunk rows have non-null embeddings on Postgres."""
    import uuid as _uuid
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    from services.embedding.ingest import chunk_and_upsert

    unique_source = f"emb-{_uuid.uuid4().hex[:8]}"
    sentinel = [float(i % 10) / 10.0 for i in range(_EMBEDDING_DIM)]

    monkeypatch.setattr(
        "services.embedding.ingest.embed_texts",
        lambda texts: [sentinel for _ in texts],
    )

    docs = [{
        "doc_id": str(_uuid.uuid4()),
        "ticker": "EMBTEST",
        "doc_type": "news",
        "source_id": unique_source,
        "published_at": None,
        "title": "Embedding test",
        "text": "NSE announcement about bonus shares for shareholders.",
    }]

    chunk_and_upsert(docs)

    db = SessionLocal()
    try:
        row = db.query(DocChunk).filter_by(source_id=unique_source).first()
        assert row is not None
        assert row.embedding is not None, "embedding must not be None after upsert"
        assert len(row.embedding) == _EMBEDDING_DIM
        assert abs(row.embedding[1] - 0.1) < 1e-4
    finally:
        db.query(DocChunk).filter_by(source_id=unique_source).delete()
        db.commit()
        db.close()
