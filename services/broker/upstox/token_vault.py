"""
Upstox token vault — P3.6

Mirrors ZerodhaTokenVault but stores broker='upstox'.
Uses the same envelope-encryption primitives from zerodha/token_vault.py.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path
from typing import Optional

from services.broker.types import TokenBundle
from services.broker.zerodha.token_vault import (
    _db_conn,
    _decrypt_token,
    _encrypt_token,
    _generate_dek,
    _unwrap_dek,
    _wrap_dek,
)

logger = logging.getLogger(__name__)

_BROKER = "upstox"


class UpstoxTokenVault:
    """Encrypt + persist Upstox TokenBundles; decrypt for API calls."""

    def store(self, user_id: str, bundle: TokenBundle) -> None:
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
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', datetime('now'))
                ON CONFLICT(user_id, broker) DO UPDATE SET
                    broker_user_id   = excluded.broker_user_id,
                    access_token_enc = excluded.access_token_enc,
                    wrapped_dek      = excluded.wrapped_dek,
                    public_token_enc = excluded.public_token_enc,
                    token_expires_at = excluded.token_expires_at,
                    status           = 'active',
                    connected_at     = datetime('now')
                """,
                (user_id, _BROKER, bundle.broker_user_id, access_enc, wrapped_dek, public_enc, expires_iso),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("Token stored for user_id=%s broker=%s", user_id, _BROKER)

    def load(self, user_id: str) -> Optional[TokenBundle]:
        conn = _db_conn()
        try:
            row = conn.execute(
                """SELECT broker_user_id, access_token_enc, wrapped_dek,
                          public_token_enc, token_expires_at
                   FROM user_broker_accounts
                   WHERE user_id=? AND broker=? AND status='active'""",
                (user_id, _BROKER),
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
            logger.error("Upstox token decryption failed for user_id=%s: %s", user_id, exc)
            return None

        import datetime as _dt
        expires_at = _dt.datetime.fromisoformat(row["token_expires_at"])
        return TokenBundle(
            access_token=access_token,
            public_token=public_token,
            broker_user_id=row["broker_user_id"],
            expires_at=expires_at,
        )

    def mark_expired(self, user_id: str) -> None:
        conn = _db_conn()
        try:
            conn.execute(
                "UPDATE user_broker_accounts SET status='expired' WHERE user_id=? AND broker=?",
                (user_id, _BROKER),
            )
            conn.commit()
        finally:
            conn.close()

    def revoke(self, user_id: str) -> None:
        conn = _db_conn()
        try:
            conn.execute(
                "DELETE FROM user_broker_accounts WHERE user_id=? AND broker=?",
                (user_id, _BROKER),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("Tokens revoked for user_id=%s broker=%s", user_id, _BROKER)
