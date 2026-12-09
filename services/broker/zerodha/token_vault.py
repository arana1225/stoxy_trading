"""
Envelope-encrypted token vault for Zerodha (and any future broker).

Encryption model (§2.3):
  1. Per-account Data Encryption Key (DEK) generated on first connect.
  2. DEK encrypted by a master key via AWS KMS or a local key (dev fallback).
  3. access_token / public_token encrypted with DEK (AES-256-GCM).
  4. ciphertext + wrapped DEK + nonce stored in user_broker_accounts.

SECURITY RULES (§2.10):
  - Raw tokens NEVER appear in logs, error messages, or serialised dicts.
  - The LLM tool catalog never receives raw tokens.
  - In dev (no KMS key), the DEK is itself encrypted with a local
    SQLCIPHER_KEY / VAULT_DEV_KEY env var. Set it in .env (never commit).
"""

from __future__ import annotations

import base64
import logging
import os
import sqlite3
from pathlib import Path
from typing import Optional

from services.broker.types import TokenBundle

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"


# ---------------------------------------------------------------------------
# Encryption helpers
# ---------------------------------------------------------------------------

def _get_crypto():
    """Return (Fernet-style helpers) via cryptography package."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # type: ignore[import]
    return AESGCM


def _generate_dek() -> bytes:
    return os.urandom(32)  # 256-bit AES key


def _wrap_dek_local(dek: bytes) -> bytes:
    """Wrap DEK using the local master key (dev/MVP fallback).

    Uses AES-256-GCM: nonce(12) + ciphertext.
    Master key source priority:
      1. KMS_KEY_ID env (AWS KMS — production path, not implemented here yet)
      2. VAULT_DEV_KEY env (explicit local key — recommended for staging)
      3. SQLCIPHER_KEY env (reuse the DB encryption key — dev convenience only)
    """
    master_key_hex = (
        os.getenv("VAULT_DEV_KEY", "")
        or os.getenv("SQLCIPHER_KEY", "")
    )
    if not master_key_hex:
        raise RuntimeError(
            "No master key available for DEK wrapping. "
            "Set VAULT_DEV_KEY (hex, 32 bytes) or SQLCIPHER_KEY in .env."
        )
    master_key = bytes.fromhex(master_key_hex) if len(master_key_hex) == 64 else master_key_hex.encode()[:32].ljust(32, b"\x00")

    AESGCM = _get_crypto()
    aesgcm = AESGCM(master_key)
    nonce = os.urandom(12)
    return nonce + aesgcm.encrypt(nonce, dek, None)


def _unwrap_dek_local(wrapped: bytes) -> bytes:
    master_key_hex = (
        os.getenv("VAULT_DEV_KEY", "")
        or os.getenv("SQLCIPHER_KEY", "")
    )
    if not master_key_hex:
        raise RuntimeError("No master key available for DEK unwrapping. Set VAULT_DEV_KEY in .env.")
    master_key = bytes.fromhex(master_key_hex) if len(master_key_hex) == 64 else master_key_hex.encode()[:32].ljust(32, b"\x00")

    AESGCM = _get_crypto()
    aesgcm = AESGCM(master_key)
    nonce, ct = wrapped[:12], wrapped[12:]
    return aesgcm.decrypt(nonce, ct, None)


def _encrypt_token(dek: bytes, plaintext: str) -> bytes:
    """Return nonce(12) + ciphertext."""
    AESGCM = _get_crypto()
    aesgcm = AESGCM(dek)
    nonce = os.urandom(12)
    return nonce + aesgcm.encrypt(nonce, plaintext.encode(), None)


def _decrypt_token(dek: bytes, blob: bytes) -> str:
    AESGCM = _get_crypto()
    aesgcm = AESGCM(dek)
    nonce, ct = blob[:12], blob[12:]
    return aesgcm.decrypt(nonce, ct, None).decode()


# ---------------------------------------------------------------------------
# KMS stub — swap _wrap_dek_local/_unwrap_dek_local here when KMS is wired
# ---------------------------------------------------------------------------

def _wrap_dek(dek: bytes) -> bytes:
    kms_key_id = os.getenv("KMS_KEY_ID", "")
    if kms_key_id:
        raise NotImplementedError(
            "AWS KMS wrapping is not yet implemented. "
            "Set VAULT_DEV_KEY instead and remove KMS_KEY_ID for now."
        )
    return _wrap_dek_local(dek)


def _unwrap_dek(wrapped: bytes) -> bytes:
    kms_key_id = os.getenv("KMS_KEY_ID", "")
    if kms_key_id:
        raise NotImplementedError("AWS KMS unwrapping is not yet implemented.")
    return _unwrap_dek_local(wrapped)


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _db_conn() -> sqlite3.Connection:
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3  # type: ignore[import]
            conn = sqlcipher3.connect(str(_DB_PATH))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(_DB_PATH))
    except ImportError:
        conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

class ZerodhaTokenVault:
    """Store and retrieve Zerodha tokens for a Stoxy user."""

    # ------------------------------------------------------------------
    # Write path: called immediately after OAuth callback
    # ------------------------------------------------------------------

    def store(self, user_id: str, bundle: TokenBundle) -> None:
        """Encrypt and upsert the token bundle into user_broker_accounts."""
        dek = _generate_dek()
        wrapped_dek = _wrap_dek(dek)
        access_enc = _encrypt_token(dek, bundle.access_token)
        public_enc = _encrypt_token(dek, bundle.public_token) if bundle.public_token else None

        expires_iso = bundle.expires_at.isoformat()

        conn = _db_conn()
        try:
            conn.execute(
                """
                INSERT INTO user_broker_accounts
                    (user_id, broker, broker_user_id,
                     access_token_enc, wrapped_dek, public_token_enc,
                     token_expires_at, status, connected_at)
                VALUES (?, 'zerodha', ?, ?, ?, ?, ?, 'active', datetime('now'))
                ON CONFLICT(user_id, broker) DO UPDATE SET
                    broker_user_id   = excluded.broker_user_id,
                    access_token_enc = excluded.access_token_enc,
                    wrapped_dek      = excluded.wrapped_dek,
                    public_token_enc = excluded.public_token_enc,
                    token_expires_at = excluded.token_expires_at,
                    status           = 'active',
                    connected_at     = datetime('now')
                """,
                (
                    user_id,
                    bundle.broker_user_id,
                    access_enc,
                    wrapped_dek,
                    public_enc,
                    expires_iso,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("Token stored for user_id=%s broker=zerodha", user_id)

    # ------------------------------------------------------------------
    # Read path: called to build a live KiteConnect session
    # ------------------------------------------------------------------

    def load(self, user_id: str) -> Optional[TokenBundle]:
        """Decrypt and return the active token for user_id, or None."""
        conn = _db_conn()
        try:
            row = conn.execute(
                """
                SELECT broker_user_id, access_token_enc, wrapped_dek,
                       public_token_enc, token_expires_at
                FROM user_broker_accounts
                WHERE user_id = ? AND broker = 'zerodha' AND status = 'active'
                """,
                (user_id,),
            ).fetchone()
        finally:
            conn.close()

        if not row:
            return None

        try:
            dek = _unwrap_dek(bytes(row["wrapped_dek"]))
            access_token = _decrypt_token(dek, bytes(row["access_token_enc"]))
            public_token: Optional[str] = None
            if row["public_token_enc"]:
                public_token = _decrypt_token(dek, bytes(row["public_token_enc"]))
        except Exception as exc:
            logger.error("Token decryption failed for user_id=%s: %s", user_id, exc)
            return None

        import datetime as _dt
        expires_at = _dt.datetime.fromisoformat(row["token_expires_at"])

        return TokenBundle(
            access_token=access_token,
            public_token=public_token,
            broker_user_id=row["broker_user_id"],
            expires_at=expires_at,
        )

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------

    def mark_expired(self, user_id: str) -> None:
        conn = _db_conn()
        try:
            conn.execute(
                "UPDATE user_broker_accounts SET status='expired' "
                "WHERE user_id=? AND broker='zerodha'",
                (user_id,),
            )
            conn.commit()
        finally:
            conn.close()

    def revoke(self, user_id: str) -> None:
        """Hard-delete tokens + account row (DPDP compliance)."""
        conn = _db_conn()
        try:
            conn.execute(
                "DELETE FROM user_broker_accounts WHERE user_id=? AND broker='zerodha'",
                (user_id,),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("Tokens revoked and deleted for user_id=%s broker=zerodha", user_id)

    def update_last_synced(self, user_id: str) -> None:
        conn = _db_conn()
        try:
            conn.execute(
                "UPDATE user_broker_accounts SET last_synced_at=datetime('now') "
                "WHERE user_id=? AND broker='zerodha'",
                (user_id,),
            )
            conn.commit()
        finally:
            conn.close()
