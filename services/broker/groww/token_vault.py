"""Groww token vault — encrypted access token + refresh material, auto-refresh.

Reuses the envelope-encryption primitives and DB helper from the Zerodha vault
(the same ones Upstox reuses). Beyond the daily access token it also persists,
encrypted under the same per-row DEK, the refresh material needed to regenerate
that token without user interaction:

    refresh_material_enc = AES-GCM( {"api_key": ..., "totp_seed": ...} )

load_or_refresh() is the entry point the sync layer uses: it returns a valid
bundle, transparently regenerating the access token via the Groww token
endpoint when the stored one has expired.

SECURITY: api_key / totp_seed / access_token are never logged; only ciphertext
is persisted.
"""

from __future__ import annotations

import datetime
import json
import logging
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

_BROKER = "groww"
# Refresh a little before the hard expiry so a sync at the boundary still lands
# on a live token.
_REFRESH_SKEW = datetime.timedelta(minutes=2)


class GrowwTokenVault:
    """Encrypt + persist Groww access tokens and TOTP refresh material."""

    def store(self, user_id: str, bundle: TokenBundle, api_key: str, totp_seed: str) -> None:
        dek = _generate_dek()
        wrapped_dek = _wrap_dek(dek)
        access_enc = _encrypt_token(dek, bundle.access_token)
        refresh_enc = _encrypt_token(dek, json.dumps({"api_key": api_key, "totp_seed": totp_seed}))
        expires_iso = bundle.expires_at.isoformat()

        conn = _db_conn()
        try:
            conn.execute(
                """
                INSERT INTO user_broker_accounts
                    (user_id, broker, broker_user_id,
                     access_token_enc, wrapped_dek, public_token_enc,
                     refresh_material_enc, token_expires_at, status, connected_at)
                VALUES (?, ?, ?, ?, ?, NULL, ?, ?, 'active', datetime('now'))
                ON CONFLICT(user_id, broker) DO UPDATE SET
                    broker_user_id       = excluded.broker_user_id,
                    access_token_enc     = excluded.access_token_enc,
                    wrapped_dek          = excluded.wrapped_dek,
                    refresh_material_enc = excluded.refresh_material_enc,
                    token_expires_at     = excluded.token_expires_at,
                    status               = 'active',
                    connected_at         = datetime('now')
                """,
                (user_id, _BROKER, bundle.broker_user_id, access_enc, wrapped_dek, refresh_enc, expires_iso),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("Token stored for user_id=%s broker=%s", user_id, _BROKER)

    def load(self, user_id: str) -> Optional[TokenBundle]:
        conn = _db_conn()
        try:
            row = conn.execute(
                """SELECT broker_user_id, access_token_enc, wrapped_dek, token_expires_at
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
        except Exception as exc:
            logger.error("Groww token decryption failed for user_id=%s: %s", user_id, exc)
            return None

        return TokenBundle(
            access_token=access_token,
            public_token=None,
            broker_user_id=row["broker_user_id"],
            expires_at=datetime.datetime.fromisoformat(row["token_expires_at"]),
        )

    def load_refresh_material(self, user_id: str) -> Optional[dict]:
        conn = _db_conn()
        try:
            row = conn.execute(
                """SELECT wrapped_dek, refresh_material_enc
                   FROM user_broker_accounts
                   WHERE user_id=? AND broker=? AND status='active'""",
                (user_id, _BROKER),
            ).fetchone()
        finally:
            conn.close()

        if not row or row["refresh_material_enc"] is None:
            return None
        try:
            dek = _unwrap_dek(bytes(row["wrapped_dek"]))
            return json.loads(_decrypt_token(dek, bytes(row["refresh_material_enc"])))
        except Exception as exc:
            logger.error("Groww refresh-material decryption failed for user_id=%s: %s", user_id, exc)
            return None

    def load_or_refresh(self, user_id: str) -> Optional[TokenBundle]:
        """Return a live bundle, regenerating the daily token if it has expired.

        Returns None when there is no active Groww account or the refresh
        material is missing/unusable (in which case the account is flagged
        expired so the UI prompts a reconnect).
        """
        bundle = self.load(user_id)
        if bundle is None:
            return None

        now = datetime.datetime.now(datetime.timezone.utc)
        if bundle.expires_at - _REFRESH_SKEW > now:
            return bundle

        material = self.load_refresh_material(user_id)
        if not material:
            self.mark_expired(user_id)
            return None

        from services.broker.groww.oauth import GrowwTokenGenerator

        try:
            fresh = GrowwTokenGenerator().generate_totp(material["api_key"], material["totp_seed"])
        except Exception as exc:
            logger.warning("Groww auto-refresh failed for user_id=%s: %s", user_id, exc)
            self.mark_expired(user_id)
            return None

        self.store(user_id, fresh, api_key=material["api_key"], totp_seed=material["totp_seed"])
        logger.info("Groww access token auto-refreshed for user_id=%s", user_id)
        return fresh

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
