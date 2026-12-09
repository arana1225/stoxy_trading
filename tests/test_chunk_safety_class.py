"""News retrieval disconnect (retest) — embedded chunks must carry safety_class.

Verified root cause: chunk_and_upsert never set DocChunk.safety_class, so every
embedded news/filing chunk had safety_class=NULL, and _pg_search_news/_pg_search_filings
filter `safety_class IN ('clean','suspicious')` — silently excluding ALL of them from
production retrieval. Source docs (news_items/filings) are already sanitised upstream,
so the embedded chunk defaults to 'clean'.
"""
from __future__ import annotations

import uuid

import pytest

pytestmark = [pytest.mark.integration]


def _cleanup(source_ids):
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    db = SessionLocal()
    try:
        for sid in source_ids:
            db.query(DocChunk).filter_by(source_id=sid).delete()
        db.commit()
    finally:
        db.close()


def test_chunk_and_upsert_sets_safety_class_from_doc():
    from services.embedding.ingest import chunk_and_upsert
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    sid = f"test-safety-{uuid.uuid4()}"
    try:
        chunk_and_upsert([{
            "doc_id": str(uuid.uuid4()), "ticker": "RELIANCE", "doc_type": "news",
            "source_id": sid, "published_at": "2026-06-22",
            "title": "Reliance Q4", "text": "Reliance Q4 net profit rose 15% YoY.",
            "safety_class": "clean",
        }])
        db = SessionLocal()
        try:
            rows = db.query(DocChunk).filter_by(source_id=sid).all()
            assert rows
            assert all(r.safety_class == "clean" for r in rows)
        finally:
            db.close()
    finally:
        _cleanup([sid])


def test_chunk_and_upsert_defaults_safety_class_clean():
    from services.embedding.ingest import chunk_and_upsert
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    sid = f"test-safety-default-{uuid.uuid4()}"
    try:
        chunk_and_upsert([{
            "doc_id": str(uuid.uuid4()), "ticker": "TCS", "doc_type": "concall",
            "source_id": sid, "title": "call", "text": "Management discussed margins.",
        }])  # no safety_class
        db = SessionLocal()
        try:
            rows = db.query(DocChunk).filter_by(source_id=sid).all()
            assert rows
            assert all(r.safety_class == "clean" for r in rows)
        finally:
            db.close()
    finally:
        _cleanup([sid])
