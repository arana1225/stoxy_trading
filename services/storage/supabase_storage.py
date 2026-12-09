"""
Supabase Storage client — Wave 0B.W5.

Wraps the Supabase Storage REST API via httpx (already in requirements).
No extra SDK dependency.

Public API
----------
    client = SupabaseStorageClient()
    path   = client.upload_raw_doc(doc_id, source_id, doc_type, content)  → str
    data   = client.download_raw_doc(path)                                  → bytes
    exists = client.exists(path)                                            → bool
    client.delete_raw_doc(path)

All methods return empty values (not exceptions) when credentials are absent
or the API call fails, so the ingestion pipeline degrades gracefully.

Bucket
------
    BUCKET = "stoxy-raw-docs"  (must exist in the Supabase project)
    Object key: "{doc_type}/{source_id}/{doc_id}.json"

Auth
----
    SUPABASE_URL         — project URL (e.g. https://<ref>.supabase.co)
    SUPABASE_SERVICE_KEY — service-role key (not anon; Storage upsert needs it)
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger("stoxy.storage.supabase")

BUCKET = "stoxy-raw-docs"

# Supabase Storage REST API path template:
#   POST   /storage/v1/object/{bucket}/{path}         upload (upsert via x-upsert header)
#   GET    /storage/v1/object/authenticated/{bucket}/{path}  download (auth required)
#   HEAD   /storage/v1/object/authenticated/{bucket}/{path}  exists check
#   DELETE /storage/v1/object/{bucket}                delete (body: {"prefixes": [path]})


class SupabaseStorageClient:
    """Thin httpx-based wrapper for Supabase Storage object operations."""

    def __init__(self) -> None:
        self._url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
        self._key = os.getenv("SUPABASE_SERVICE_KEY") or ""
        self._enabled = bool(self._url and self._key)
        self._bucket_ensured = False  # lazy one-time create guard

    # ------------------------------------------------------------------
    # Path helpers
    # ------------------------------------------------------------------

    def object_key(self, *, doc_id: str, source_id: str, doc_type: str) -> str:
        """Return the canonical object key for a raw doc."""
        return f"{doc_type}/{source_id}/{doc_id}.json"

    # ------------------------------------------------------------------
    # Bucket lifecycle
    # ------------------------------------------------------------------

    def ensure_bucket(self) -> bool:
        """Create the bucket if it doesn't exist. Returns True on success."""
        if not self._enabled:
            return False
        if self._bucket_ensured:
            return True
        try:
            import httpx
            import json as _json
            url = f"{self._url}/storage/v1/bucket"
            headers = {
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
            }
            # Try to create; Supabase returns 409 if already exists — both are success.
            resp = httpx.post(
                url,
                content=_json.dumps({"id": BUCKET, "name": BUCKET, "public": False}).encode(),
                headers=headers,
                timeout=10,
            )
            # 409 = already exists → that's fine; Supabase also returns 400 with
            # error "Duplicate" for some SDK versions, so catch both.
            body = resp.text
            already_exists = resp.status_code == 409 or (
                resp.status_code == 400 and "Duplicate" in body
            )
            if resp.status_code in (200, 201) or already_exists:
                self._bucket_ensured = True
                logger.debug("ensure_bucket: bucket '%s' ready (HTTP %d)", BUCKET, resp.status_code)
                return True
            logger.warning("ensure_bucket: HTTP %d: %s", resp.status_code, resp.text[:200])
            return False
        except Exception as exc:
            logger.warning("ensure_bucket: failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Core operations
    # ------------------------------------------------------------------

    def upload_raw_doc(
        self,
        *,
        doc_id: str,
        source_id: str,
        doc_type: str,
        content: bytes,
    ) -> str:
        """Upload content and return the object key, or '' on failure."""
        if not self._enabled:
            logger.debug("upload_raw_doc: no credentials — skipping upload")
            return ""

        self.ensure_bucket()

        path = self.object_key(doc_id=doc_id, source_id=source_id, doc_type=doc_type)
        url = f"{self._url}/storage/v1/object/{BUCKET}/{path}"
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/octet-stream",
            # x-upsert: true → overwrite on re-ingestion (idempotent)
            "x-upsert": "true",
        }
        try:
            import httpx
            resp = httpx.put(url, content=content, headers=headers, timeout=30)
            if resp.status_code in (200, 201):
                logger.debug("upload_raw_doc: uploaded %s (%d bytes)", path, len(content))
                return path
            logger.warning(
                "upload_raw_doc: HTTP %d for path=%s: %s",
                resp.status_code,
                path,
                resp.text[:200],
            )
            return ""
        except Exception as exc:
            logger.warning("upload_raw_doc: failed for path=%s: %s", path, exc)
            return ""

    def download_raw_doc(self, path: str) -> bytes:
        """Download and return raw bytes, or b'' on failure."""
        if not self._enabled:
            logger.debug("download_raw_doc: no credentials — returning b''")
            return b""

        url = f"{self._url}/storage/v1/object/authenticated/{BUCKET}/{path}"
        headers = {"Authorization": f"Bearer {self._key}"}
        try:
            import httpx
            resp = httpx.get(url, headers=headers, timeout=30)
            if resp.status_code == 200:
                return resp.content
            logger.warning(
                "download_raw_doc: HTTP %d for path=%s", resp.status_code, path
            )
            return b""
        except Exception as exc:
            logger.warning("download_raw_doc: failed for path=%s: %s", path, exc)
            return b""

    def exists(self, path: str) -> bool:
        """Return True if the object exists in storage."""
        if not self._enabled:
            return False

        url = f"{self._url}/storage/v1/object/info/authenticated/{BUCKET}/{path}"
        headers = {"Authorization": f"Bearer {self._key}"}
        try:
            import httpx
            resp = httpx.get(url, headers=headers, timeout=10)
            return resp.status_code == 200
        except Exception as exc:
            logger.warning("exists: failed for path=%s: %s", path, exc)
            return False

    def delete_raw_doc(self, path: str) -> bool:
        """Delete an object. Returns True on success, False otherwise."""
        if not self._enabled:
            return False

        url = f"{self._url}/storage/v1/object/{BUCKET}"
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
        }
        try:
            import httpx
            import json
            req = httpx.Request(
                "DELETE", url,
                headers=headers,
                content=json.dumps({"prefixes": [path]}).encode(),
            )
            with httpx.Client(timeout=10) as hclient:
                resp = hclient.send(req)
            if resp.status_code == 200:
                logger.debug("delete_raw_doc: deleted %s", path)
                return True
            logger.warning(
                "delete_raw_doc: HTTP %d for path=%s: %s",
                resp.status_code,
                path,
                resp.text[:200],
            )
            return False
        except Exception as exc:
            logger.warning("delete_raw_doc: failed for path=%s: %s", path, exc)
            return False


# Module-level singleton — ingest.py imports _upload_raw_doc from here
_client = SupabaseStorageClient()


def _upload_raw_doc(*, doc_id: str, source_id: str, doc_type: str, content: bytes) -> str:
    """Convenience wrapper used by ingest.py (and patchable in tests)."""
    return _client.upload_raw_doc(
        doc_id=doc_id,
        source_id=source_id,
        doc_type=doc_type,
        content=content,
    )
