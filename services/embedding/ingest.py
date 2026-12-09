"""
Doc-chunk ingestion pipeline — Wave 0B.W4.

Public API
----------
    chunk_and_upsert(docs: list[DocInput]) -> int

DocInput is a dict with keys:
    doc_id       str  (UUID as string — caller provides)
    ticker       str | None
    doc_type     str  ("news" | "filing" | "definition")
    source_id    str  (unique identifier for the source document)
    published_at str | None  (ISO-8601 datetime string or None)
    title        str | None
    text         str  (raw document text to chunk + embed)

Returns the total number of DocChunk rows upserted (across all docs).

Idempotency: rows are matched by (source_id, chunk_index). If a row already
exists with those keys, it is replaced (embedding + text refreshed).

When embed_texts returns [] (no API key or error), chunks are inserted with
embedding=NULL. This keeps the table usable for ILIKE search while HNSW
queries degrade gracefully (no results, no crash).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional, TypedDict

from services.embedding.chunker import chunk_document
from services.embedding.gemini_embedder import embed_texts
from services.storage.supabase_storage import _upload_raw_doc

logger = logging.getLogger("stoxy.embedding.ingest")

_CHUNK_SIZE = 1000
_OVERLAP = 150


class DocInput(TypedDict, total=False):
    doc_id: str
    ticker: Optional[str]
    doc_type: str
    source_id: str
    published_at: Optional[str]
    title: Optional[str]
    text: str


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None)  # store naive UTC in SQLite
    except Exception:
        return None


def chunk_and_upsert(docs: list[DocInput], *, store_raw: bool = False) -> int:
    """
    Chunk, embed, and upsert documents into doc_chunks.

    When store_raw=True, the raw document JSON is uploaded to Supabase Storage
    before chunking. The returned object path is stored in DocChunk.object_storage_path.
    Upload failures are non-fatal: chunking/embedding continues regardless.

    Returns total rows upserted. Safe on empty input (returns 0).
    """
    if not docs:
        return 0

    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    total_upserted = 0

    for doc in docs:
        raw_text = (doc.get("text") or "").strip()
        if not raw_text:
            logger.debug("chunk_and_upsert: skipping doc with empty text (source_id=%s)", doc.get("source_id"))
            continue

        chunks = chunk_document(raw_text, chunk_size=_CHUNK_SIZE, overlap=_OVERLAP)
        if not chunks:
            continue

        # Embed all chunks in one batched call
        chunk_texts = [c["text"] for c in chunks]
        embeddings = embed_texts(chunk_texts)  # [] when API unavailable

        source_id = doc.get("source_id") or str(uuid.uuid4())
        doc_id_raw = doc.get("doc_id")
        doc_id = _parse_uuid(doc_id_raw)
        ticker = (doc.get("ticker") or None)
        if ticker:
            ticker = ticker.upper()
        doc_type = doc.get("doc_type", "news")
        title = doc.get("title") or None
        published_at = _parse_dt(doc.get("published_at"))
        # Source docs (news_items/filings) are sanitised upstream; transcripts are
        # official exchange PDFs. Default 'clean' so chunks are not silently excluded
        # by the safety_class IN ('clean','suspicious') retrieval filter.
        safety_class = doc.get("safety_class") or "clean"
        event_type = doc.get("event_type") or None
        sectors = doc.get("sectors") or None

        # Optionally persist raw document to object storage before chunking
        object_storage_path: Optional[str] = None
        if store_raw:
            import json as _json
            raw_payload = _json.dumps({
                "doc_id": doc_id_raw or str(doc_id),
                "ticker": doc.get("ticker"),
                "doc_type": doc_type,
                "source_id": source_id,
                "published_at": doc.get("published_at"),
                "title": title,
                "text": raw_text,
            }).encode()
            uploaded = _upload_raw_doc(
                doc_id=str(doc_id),
                source_id=source_id,
                doc_type=doc_type,
                content=raw_payload,
            )
            object_storage_path = uploaded or None

        db = SessionLocal()
        try:
            for i, chunk in enumerate(chunks):
                embedding = embeddings[i] if i < len(embeddings) else None

                # Upsert: delete existing row with same (source_id, chunk_index)
                # then insert fresh. This is the simplest idempotent pattern that
                # works on both SQLite and Postgres without MERGE/ON CONFLICT.
                existing = (
                    db.query(DocChunk)
                    .filter_by(source_id=source_id, chunk_index=chunk["chunk_index"])
                    .first()
                )
                if existing is not None:
                    db.delete(existing)
                    db.flush()

                row = DocChunk(
                    id=uuid.uuid4(),
                    doc_id=doc_id,
                    ticker=ticker,
                    doc_type=doc_type,
                    source_id=source_id,
                    chunk_index=chunk["chunk_index"],
                    title=title,
                    chunk_text=chunk["text"],
                    published_at=published_at,
                    safety_class=safety_class,
                    event_type=event_type,
                    sectors=sectors,
                    embedding=embedding,
                    object_storage_path=object_storage_path,
                )
                db.add(row)
                total_upserted += 1

            db.commit()
            logger.debug(
                "chunk_and_upsert: upserted %d chunks for source_id=%s (object_storage_path=%s)",
                len(chunks),
                source_id,
                object_storage_path,
            )
        except Exception as exc:
            db.rollback()
            logger.warning("chunk_and_upsert: failed for source_id=%s: %s", source_id, exc)
            total_upserted -= len(chunks)  # undo count for failed doc
        finally:
            db.close()

    return max(0, total_upserted)


def _parse_uuid(value: Optional[str]) -> uuid.UUID:
    if not value:
        return uuid.uuid4()
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError):
        return uuid.uuid4()
