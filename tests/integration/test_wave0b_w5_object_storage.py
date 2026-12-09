"""Wave 0B.W5 — TDD RED tests for Supabase Storage object store.

Three units under test:
  1. SupabaseStorageClient          — upload / download / exists / delete via Supabase REST API
  2. chunk_and_upsert (store_raw)   — ingest.py uploads raw doc before chunking when store_raw=True
  3. object_storage_path column     — DocChunk stores the path returned by upload

Contract:
  - upload_raw_doc(doc_id, source_id, doc_type, content) → str path on success, "" on failure/no creds
  - download_raw_doc(path) → bytes on success, b"" on failure/no creds
  - exists(path) → bool (False if no creds)
  - All methods degrade gracefully when SUPABASE_URL / SUPABASE_SERVICE_KEY are absent
  - chunk_and_upsert(docs, store_raw=True) calls upload_raw_doc for each doc
  - DocChunk.object_storage_path stores the returned path (None when upload skipped)

Note: live Supabase tests are skipped when SUPABASE_SERVICE_KEY is absent.
"""
from __future__ import annotations

import json
import os
import uuid

import pytest

from services.db.session import DATABASE_URL

_IS_POSTGRES = DATABASE_URL.startswith("postgresql")
_HAS_SUPABASE_CREDS = bool(
    os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_KEY")
)


# ---------------------------------------------------------------------------
# 1. SupabaseStorageClient — module importable + interface
# ---------------------------------------------------------------------------

def test_storage_client_module_importable():
    """The storage client module must be importable with no credentials."""
    from services.storage.supabase_storage import SupabaseStorageClient  # noqa: F401


def test_storage_client_instantiates_without_creds(monkeypatch):
    """SupabaseStorageClient can be instantiated when env vars are absent."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    from services.storage.supabase_storage import SupabaseStorageClient
    client = SupabaseStorageClient()
    assert client is not None


def test_upload_returns_empty_string_without_creds(monkeypatch):
    """upload_raw_doc returns '' (not an exception) when credentials are absent."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    from services.storage.supabase_storage import SupabaseStorageClient
    client = SupabaseStorageClient()
    result = client.upload_raw_doc(
        doc_id=str(uuid.uuid4()),
        source_id="test-source",
        doc_type="news",
        content=b'{"headline": "Test"}',
    )
    assert result == "", f"Expected '' without creds, got {result!r}"


def test_download_returns_empty_bytes_without_creds(monkeypatch):
    """download_raw_doc returns b'' when credentials are absent."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    from services.storage.supabase_storage import SupabaseStorageClient
    client = SupabaseStorageClient()
    result = client.download_raw_doc("news/some-source/some-id.json")
    assert result == b""


def test_exists_returns_false_without_creds(monkeypatch):
    """exists() returns False when credentials are absent."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    from services.storage.supabase_storage import SupabaseStorageClient
    client = SupabaseStorageClient()
    assert client.exists("news/some-source/some-id.json") is False


def test_object_key_format():
    """object_key() returns '{doc_type}/{source_id}/{doc_id}.json'."""
    from services.storage.supabase_storage import SupabaseStorageClient
    client = SupabaseStorageClient()
    key = client.object_key(
        doc_id="abc123",
        source_id="moneycontrol-reliance-q4",
        doc_type="news",
    )
    assert key == "news/moneycontrol-reliance-q4/abc123.json"


# ---------------------------------------------------------------------------
# 2. Live Supabase tests (skipped without SUPABASE_SERVICE_KEY)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(
    not _HAS_SUPABASE_CREDS,
    reason="SUPABASE_URL or SUPABASE_SERVICE_KEY not set — live storage test skipped",
)
def test_upload_and_download_roundtrip():
    """Upload a JSON blob, download it back, verify contents match (live Supabase)."""
    from services.storage.supabase_storage import SupabaseStorageClient

    client = SupabaseStorageClient()
    doc_id = f"test-{uuid.uuid4().hex[:8]}"
    source_id = f"pytest-roundtrip-{uuid.uuid4().hex[:8]}"
    payload = {"ticker": "RELIANCE", "headline": "Test roundtrip"}
    content = json.dumps(payload).encode()

    path = client.upload_raw_doc(
        doc_id=doc_id,
        source_id=source_id,
        doc_type="news",
        content=content,
    )
    assert path, "upload_raw_doc must return a non-empty path on success"
    assert path == client.object_key(doc_id=doc_id, source_id=source_id, doc_type="news")

    downloaded = client.download_raw_doc(path)
    assert downloaded == content, "Downloaded bytes must match uploaded bytes"

    # Cleanup
    client.delete_raw_doc(path)


@pytest.mark.skipif(
    not _HAS_SUPABASE_CREDS,
    reason="SUPABASE_URL or SUPABASE_SERVICE_KEY not set — live storage test skipped",
)
def test_upload_is_idempotent():
    """Uploading the same doc_id twice succeeds (upsert, not error)."""
    from services.storage.supabase_storage import SupabaseStorageClient

    client = SupabaseStorageClient()
    doc_id = f"idem-{uuid.uuid4().hex[:8]}"
    source_id = f"pytest-idem-{uuid.uuid4().hex[:8]}"
    content_v1 = b'{"version": 1}'
    content_v2 = b'{"version": 2}'

    path1 = client.upload_raw_doc(doc_id=doc_id, source_id=source_id, doc_type="filing", content=content_v1)
    path2 = client.upload_raw_doc(doc_id=doc_id, source_id=source_id, doc_type="filing", content=content_v2)

    assert path1 == path2, "Same doc_id must produce the same path"
    downloaded = client.download_raw_doc(path2)
    assert downloaded == content_v2, "Second upload must overwrite first"

    client.delete_raw_doc(path1)


@pytest.mark.skipif(
    not _HAS_SUPABASE_CREDS,
    reason="SUPABASE_URL or SUPABASE_SERVICE_KEY not set — live storage test skipped",
)
def test_exists_true_after_upload_false_after_delete():
    """exists() returns True after upload, False after delete."""
    from services.storage.supabase_storage import SupabaseStorageClient

    client = SupabaseStorageClient()
    doc_id = f"ex-{uuid.uuid4().hex[:8]}"
    source_id = f"pytest-ex-{uuid.uuid4().hex[:8]}"
    path = client.upload_raw_doc(
        doc_id=doc_id, source_id=source_id, doc_type="definition",
        content=b'{"term": "EBITDA"}',
    )
    assert client.exists(path) is True
    client.delete_raw_doc(path)
    assert client.exists(path) is False


# ---------------------------------------------------------------------------
# 3. chunk_and_upsert store_raw integration
# ---------------------------------------------------------------------------

def test_chunk_and_upsert_store_raw_false_by_default(monkeypatch):
    """chunk_and_upsert does NOT call upload_raw_doc unless store_raw=True."""
    upload_calls = []

    def fake_upload(**kwargs):
        upload_calls.append(kwargs)
        return "fake/path/doc.json"

    monkeypatch.setattr(
        "services.embedding.ingest.embed_texts",
        lambda texts: [],
    )

    # Patch at module level so ingest.py's import sees the mock
    import services.embedding.ingest as ingest_mod
    monkeypatch.setattr(ingest_mod, "_upload_raw_doc", fake_upload, raising=False)

    from services.embedding.ingest import chunk_and_upsert
    chunk_and_upsert([{
        "doc_id": str(uuid.uuid4()),
        "ticker": "TCS",
        "doc_type": "news",
        "source_id": f"no-upload-{uuid.uuid4().hex[:8]}",
        "published_at": None,
        "title": "TCS Q4",
        "text": "TCS reported strong quarterly results.",
    }])
    assert upload_calls == [], "upload must NOT be called when store_raw is default/False"


def test_chunk_and_upsert_store_raw_true_calls_upload(monkeypatch):
    """chunk_and_upsert calls _upload_raw_doc once per doc when store_raw=True."""
    upload_calls = []

    def fake_upload(doc_id, source_id, doc_type, content):
        upload_calls.append({"doc_id": doc_id, "source_id": source_id, "doc_type": doc_type})
        return f"news/{source_id}/{doc_id}.json"

    monkeypatch.setattr(
        "services.embedding.ingest.embed_texts",
        lambda texts: [],
    )
    import services.embedding.ingest as ingest_mod
    monkeypatch.setattr(ingest_mod, "_upload_raw_doc", fake_upload)

    from services.embedding.ingest import chunk_and_upsert
    source_id = f"store-raw-{uuid.uuid4().hex[:8]}"
    chunk_and_upsert(
        [{
            "doc_id": str(uuid.uuid4()),
            "ticker": "INFY",
            "doc_type": "news",
            "source_id": source_id,
            "published_at": None,
            "title": "Infosys guidance",
            "text": "Infosys raised its revenue guidance for FY26.",
        }],
        store_raw=True,
    )
    assert len(upload_calls) == 1
    assert upload_calls[0]["source_id"] == source_id
    assert upload_calls[0]["doc_type"] == "news"


# ---------------------------------------------------------------------------
# 4. DocChunk.object_storage_path column (Postgres only)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not _IS_POSTGRES, reason="DocChunk writes only tested on Postgres")
def test_doc_chunk_object_storage_path_stored(monkeypatch):
    """When store_raw=True, inserted DocChunk rows carry object_storage_path."""
    from services.db.models import _EMBEDDING_DIM
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    fake_path = "news/pytest-osp/test-doc.json"

    def fake_upload(doc_id, source_id, doc_type, content):
        return fake_path

    monkeypatch.setattr(
        "services.embedding.ingest.embed_texts",
        lambda texts: [[0.0] * _EMBEDDING_DIM for _ in texts],
    )
    import services.embedding.ingest as ingest_mod
    monkeypatch.setattr(ingest_mod, "_upload_raw_doc", fake_upload)

    from services.embedding.ingest import chunk_and_upsert
    source_id = f"osp-{uuid.uuid4().hex[:8]}"
    chunk_and_upsert(
        [{
            "doc_id": str(uuid.uuid4()),
            "ticker": "WIPRO",
            "doc_type": "news",
            "source_id": source_id,
            "published_at": None,
            "title": "Wipro filing",
            "text": "Wipro announced a strategic partnership with a global cloud provider.",
        }],
        store_raw=True,
    )

    db = SessionLocal()
    try:
        rows = db.query(DocChunk).filter_by(source_id=source_id).all()
        assert rows, "Expected DocChunk rows after upsert"
        for row in rows:
            assert row.object_storage_path == fake_path, (
                f"Expected object_storage_path={fake_path!r}, got {row.object_storage_path!r}"
            )
    finally:
        db.query(DocChunk).filter_by(source_id=source_id).delete()
        db.commit()
        db.close()
