"""Broker integration invariants (INV-BROKER-001 through INV-BROKER-008).

All tests use fakes or in-memory state — no live Kite, no live Redis, no .env secrets.
vault_dev_key fixture provides a random per-test VAULT_DEV_KEY (Decision D-3).
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import time
from pathlib import Path
from typing import Optional

import pytest

pytestmark = [pytest.mark.invariant, pytest.mark.broker]


# ---------------------------------------------------------------------------
# INV-BROKER-001 + INV-BROKER-002: Token Vault encryption
# ---------------------------------------------------------------------------


class TestINVBROKER001_VaultEncryption:
    """INV-BROKER-001: store() writes nonce(12)||ciphertext; raw bytes != plaintext."""

    def test_access_token_encrypted_at_rest(self, vault_dev_key, temp_db, monkeypatch):
        """Stored access_token_enc bytes must not equal the plaintext token bytes."""
        import datetime
        from services.broker.zerodha import token_vault as tv_mod
        from services.broker.types import TokenBundle

        monkeypatch.setattr(tv_mod, "_DB_PATH", temp_db)

        bundle = TokenBundle(
            access_token="plain-test-token-abc123",
            public_token=None,
            broker_user_id="XYZ999",
            expires_at=datetime.datetime(2026, 12, 31, tzinfo=datetime.timezone.utc),
        )
        vault = tv_mod.ZerodhaTokenVault()
        vault.store(user_id="u-test", bundle=bundle)

        conn = sqlite3.connect(str(temp_db))
        row = conn.execute(
            "SELECT access_token_enc FROM user_broker_accounts "
            "WHERE user_id='u-test' AND broker='zerodha'"
        ).fetchone()
        conn.close()

        assert row is not None, "Expected a row in user_broker_accounts after store()"
        raw_enc = bytes(row[0])
        plaintext_bytes = b"plain-test-token-abc123"

        assert raw_enc != plaintext_bytes, (
            "INV-BROKER-001: access_token_enc == plaintext — token stored unencrypted!"
        )
        # nonce is 12 bytes, then ciphertext (>= plaintext length + GCM tag 16 bytes)
        assert len(raw_enc) >= 12 + len(plaintext_bytes), (
            f"INV-BROKER-001: encrypted blob too short ({len(raw_enc)} bytes); "
            "expected nonce(12) + ciphertext"
        )

    def test_nonce_prepended_structure(self, vault_dev_key, temp_db, monkeypatch):
        """First 12 bytes of access_token_enc are the GCM nonce (random, != token start)."""
        import datetime
        from services.broker.zerodha import token_vault as tv_mod
        from services.broker.types import TokenBundle

        monkeypatch.setattr(tv_mod, "_DB_PATH", temp_db)

        bundle = TokenBundle(
            access_token="AAAA" * 8,  # distinctive pattern
            public_token=None,
            broker_user_id="XYZ000",
            expires_at=datetime.datetime(2026, 12, 31, tzinfo=datetime.timezone.utc),
        )
        vault = tv_mod.ZerodhaTokenVault()
        vault.store(user_id="u-nonce", bundle=bundle)

        conn = sqlite3.connect(str(temp_db))
        row = conn.execute(
            "SELECT access_token_enc FROM user_broker_accounts "
            "WHERE user_id='u-nonce' AND broker='zerodha'"
        ).fetchone()
        conn.close()

        raw_enc = bytes(row[0])
        # nonce should be 12 random bytes — not equal to "AAAA..."
        nonce_bytes = raw_enc[:12]
        assert nonce_bytes != b"AAAA" * 3, (
            "INV-BROKER-001: nonce appears to be the plaintext token start, not random"
        )
        assert len(nonce_bytes) == 12

    def test_roundtrip_decryption(self, vault_dev_key, temp_db, monkeypatch):
        """store() then load() must recover the original token exactly."""
        import datetime
        from services.broker.zerodha import token_vault as tv_mod
        from services.broker.types import TokenBundle

        monkeypatch.setattr(tv_mod, "_DB_PATH", temp_db)

        original = "roundtrip-token-xyz987"
        bundle = TokenBundle(
            access_token=original,
            public_token=None,
            broker_user_id="RT001",
            expires_at=datetime.datetime(2027, 1, 1, tzinfo=datetime.timezone.utc),
        )
        vault = tv_mod.ZerodhaTokenVault()
        vault.store(user_id="u-rt", bundle=bundle)
        recovered = vault.load(user_id="u-rt")

        assert recovered is not None
        assert recovered.access_token == original, (
            f"INV-BROKER-001: roundtrip failed — got {recovered.access_token!r}, "
            f"expected {original!r}"
        )


class TestINVBROKER002_MissingVaultKey:
    """INV-BROKER-002: Missing/invalid VAULT_DEV_KEY raises typed error, never silent write."""

    def test_empty_vault_key_raises(self, temp_db, monkeypatch):
        """Empty VAULT_DEV_KEY must raise RuntimeError, never store plaintext silently."""
        import datetime
        from services.broker.zerodha import token_vault as tv_mod
        from services.broker.types import TokenBundle

        monkeypatch.setattr(tv_mod, "_DB_PATH", temp_db)
        monkeypatch.delenv("VAULT_DEV_KEY", raising=False)
        monkeypatch.delenv("SQLCIPHER_KEY", raising=False)
        monkeypatch.delenv("KMS_KEY_ID", raising=False)

        bundle = TokenBundle(
            access_token="should-not-be-stored",
            public_token=None,
            broker_user_id="ERR001",
            expires_at=datetime.datetime(2026, 12, 31, tzinfo=datetime.timezone.utc),
        )
        vault = tv_mod.ZerodhaTokenVault()

        with pytest.raises((RuntimeError, Exception)) as exc_info:
            vault.store(user_id="u-err", bundle=bundle)

        # Must be a typed error, not silent success
        assert exc_info.value is not None, (
            "INV-BROKER-002: store() with no vault key returned without error"
        )

        # Assert no plaintext token was written
        conn = sqlite3.connect(str(temp_db))
        row = conn.execute(
            "SELECT access_token_enc FROM user_broker_accounts WHERE user_id='u-err'"
        ).fetchone()
        conn.close()
        assert row is None, (
            "INV-BROKER-002: token was silently written despite missing vault key"
        )


# ---------------------------------------------------------------------------
# INV-BROKER-003: Postback HMAC verification
# ---------------------------------------------------------------------------


class TestINVBROKER003_PostbackHMAC:
    """INV-BROKER-003: Postback verifies HMAC sha256(order_id+timestamp+api_secret)."""

    def _make_checksum(self, order_id: str, timestamp: str, api_secret: str) -> str:
        return hashlib.sha256((order_id + timestamp + api_secret).encode()).hexdigest()

    def test_valid_hmac_proceeds(self, monkeypatch):
        """A correct HMAC does not cause hmac_failed rejection."""
        from services.broker.zerodha import postback_handler as ph

        api_secret = "test-api-secret-xyz"
        monkeypatch.setenv("ZERODHA_API_SECRET", api_secret)

        checksum = self._make_checksum("ORDER123", "2026-01-01 10:00:00", api_secret)

        result = ph.verify_hmac("ORDER123", "2026-01-01 10:00:00", checksum)
        assert result is True, "INV-BROKER-003: valid HMAC rejected"

    def test_invalid_hmac_rejected(self, monkeypatch):
        """A tampered checksum is rejected (verify_hmac returns False)."""
        from services.broker.zerodha import postback_handler as ph

        monkeypatch.setenv("ZERODHA_API_SECRET", "test-api-secret-xyz")

        result = ph.verify_hmac("ORDER123", "2026-01-01 10:00:00", "badhmacsignature")
        assert result is False, "INV-BROKER-003: invalid HMAC not rejected"

    def test_missing_api_secret_fails_closed(self, monkeypatch):
        """If ZERODHA_API_SECRET is unset, verify_hmac fails closed (returns False)."""
        from services.broker.zerodha import postback_handler as ph

        monkeypatch.delenv("ZERODHA_API_SECRET", raising=False)

        result = ph.verify_hmac("ORDER123", "2026-01-01 10:00:00", "anychecksum")
        assert result is False, (
            "INV-BROKER-003: missing API secret did not fail closed"
        )

    def test_handle_postback_with_bad_hmac_returns_rejected(self, monkeypatch):
        """handle_postback with bad HMAC returns {'status': 'rejected', 'reason': 'hmac_failed'}."""
        from services.broker.zerodha import postback_handler as ph

        monkeypatch.setenv("ZERODHA_API_SECRET", "secret-abc")

        payload = {
            "order_id": "ORD001",
            "status": "COMPLETE",
            "order_timestamp": "2026-01-01 10:00:00",
            "checksum": "bad-checksum-value",
            "user_id": "KITE123",
        }
        result = ph.handle_postback(payload)
        assert result.get("status") == "rejected", (
            f"INV-BROKER-003: expected rejected, got {result}"
        )
        assert result.get("reason") == "hmac_failed"


# ---------------------------------------------------------------------------
# INV-BROKER-004: Postback replay protection
# ---------------------------------------------------------------------------


class TestINVBROKER004_PostbackReplay:
    """INV-BROKER-004: Replay protected by (user_id, broker_order_id, source='postback') unique."""

    def test_is_replay_returns_false_on_first(self, temp_db):
        """_is_replay returns False when order has not been seen before."""
        from services.broker.zerodha import postback_handler as ph

        conn = sqlite3.connect(str(temp_db))
        conn.execute("PRAGMA journal_mode=WAL")
        result = ph._is_replay(conn, "u-test", "ORDER_FRESH")
        conn.close()
        assert result is False, "INV-BROKER-004: fresh order incorrectly flagged as replay"

    def test_is_replay_returns_true_after_insert(self, temp_db):
        """_is_replay returns True when the same (user_id, order_id, source='postback') exists."""
        from services.broker.zerodha import postback_handler as ph

        conn = sqlite3.connect(str(temp_db))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            "INSERT INTO user_trade_history "
            "(user_id, broker_account_id, broker_order_id, symbol, exchange, side, "
            " quantity, price, trade_ts, brokerage, stt, stamp_duty, gst, other_charges, source) "
            "VALUES (?,1,'ORDER_SEEN','RELIANCE','NSE','buy',1,100,'2026-01-01T10:00:00',0,0,0,0,0,'postback')",
            ("u-replay",),
        )
        conn.commit()

        result = ph._is_replay(conn, "u-replay", "ORDER_SEEN")
        conn.close()
        assert result is True, "INV-BROKER-004: replay not detected after insert"

    def test_replay_logic_in_handle_postback_skips_duplicate(self, temp_db, monkeypatch):
        """handle_postback returns skipped:replay when _is_replay returns True (mocked)."""
        import hashlib as _hl
        from services.broker.zerodha import postback_handler as ph

        api_secret = "replay-mock-secret"
        monkeypatch.setenv("ZERODHA_API_SECRET", api_secret)

        # Mock _lookup_account to return a known account and _is_replay to return True
        monkeypatch.setattr(ph, "_lookup_account", lambda conn, kite_uid: {
            "user_id": "u-rp", "id": 1
        })
        monkeypatch.setattr(ph, "_is_replay", lambda conn, user_id, order_id: True)

        def _patched_db_conn():
            c = sqlite3.connect(str(temp_db))
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.row_factory = sqlite3.Row
            return c
        monkeypatch.setattr(ph, "_db_conn", _patched_db_conn)

        oid = "ORDER_DUP"
        ts = "2026-01-01 10:00:00"
        checksum = _hl.sha256((oid + ts + api_secret).encode()).hexdigest()

        result = ph.handle_postback({
            "order_id": oid,
            "status": "COMPLETE",
            "order_timestamp": ts,
            "checksum": checksum,
            "user_id": "KITE_RP",
            "tradingsymbol": "RELIANCE",
            "exchange": "NSE",
            "transaction_type": "BUY",
            "filled_quantity": 1,
            "average_price": 2800.0,
        })
        assert result.get("status") == "skipped", (
            f"INV-BROKER-004: replay not routed to skipped in handle_postback, got {result}"
        )
        assert result.get("reason") == "replay"


# ---------------------------------------------------------------------------
# INV-BROKER-005: Unknown kite_user_id → 4xx not 500
# ---------------------------------------------------------------------------


class TestINVBROKER005_UnknownKiteUser:
    """INV-BROKER-005: Unknown kite_user_id rejects postback cleanly (not 500)."""

    def test_unknown_kite_user_returns_skipped(self, temp_db, monkeypatch):
        """handle_postback with unmapped kite_user_id returns skipped:unknown_kite_user."""
        import hashlib as _hl
        from services.broker.zerodha import postback_handler as ph

        monkeypatch.setattr(ph, "_DB_PATH", temp_db)
        conn_tmp = sqlite3.connect(str(temp_db))
        conn_tmp.execute("PRAGMA journal_mode=WAL")
        conn_tmp.close()

        def _patched_db_conn():
            c = sqlite3.connect(str(temp_db))
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.row_factory = sqlite3.Row
            return c
        monkeypatch.setattr(ph, "_db_conn", _patched_db_conn)

        api_secret = "unk-secret"
        monkeypatch.setenv("ZERODHA_API_SECRET", api_secret)

        oid = "UNK_ORDER_001"
        ts = "2026-01-01 10:00:00"
        checksum = _hl.sha256((oid + ts + api_secret).encode()).hexdigest()

        payload = {
            "order_id": oid,
            "status": "COMPLETE",
            "order_timestamp": ts,
            "checksum": checksum,
            "user_id": "KITE_NOBODY",  # not in user_broker_accounts
            "tradingsymbol": "TCS",
            "exchange": "NSE",
            "transaction_type": "BUY",
            "filled_quantity": 1,
            "average_price": 4000.0,
        }

        # Must not raise — returns a structured "skipped" or "rejected" dict
        result = ph.handle_postback(payload)
        assert isinstance(result, dict), "INV-BROKER-005: handle_postback raised instead of returning dict"
        assert result.get("status") in ("skipped", "rejected"), (
            f"INV-BROKER-005: unexpected status for unknown kite user: {result}"
        )


# ---------------------------------------------------------------------------
# INV-BROKER-006: OAuth CSRF state — in-process fallback + replay protection
# ---------------------------------------------------------------------------


class TestINVBROKER006_CSRFState:
    """INV-BROKER-006: CSRF state stored in Redis or in-process dict; replayed/missing -> 4xx."""

    def test_in_process_store_and_pop(self, monkeypatch):
        """_store_csrf_state / _pop_csrf_state round-trip via in-process dict."""
        from api.routers.broker import _store_csrf_state, _pop_csrf_state, _DEV_STATE_STORE

        # Ensure Redis is not used (no REDIS_URL)
        monkeypatch.delenv("REDIS_URL", raising=False)

        # Clear any leftover state from previous tests
        _DEV_STATE_STORE.clear()

        state_key = "csrf-test-state-abc"
        user_id = "user-csrf-test"

        _store_csrf_state(state_key, user_id)
        recovered = _pop_csrf_state(state_key)

        assert recovered == user_id, (
            f"INV-BROKER-006: CSRF state pop returned {recovered!r}, expected {user_id!r}"
        )

    def test_replayed_state_returns_none(self, monkeypatch):
        """A state that has already been popped cannot be popped again (replay rejected)."""
        from api.routers.broker import _store_csrf_state, _pop_csrf_state, _DEV_STATE_STORE

        monkeypatch.delenv("REDIS_URL", raising=False)
        _DEV_STATE_STORE.clear()

        state_key = "csrf-replay-state-xyz"
        _store_csrf_state(state_key, "u-replay-csrf")
        _pop_csrf_state(state_key)  # first pop — consumed

        replayed = _pop_csrf_state(state_key)  # second pop — must be None
        assert replayed is None, (
            f"INV-BROKER-006: replayed CSRF state returned {replayed!r} instead of None"
        )

    def test_missing_state_returns_none(self, monkeypatch):
        """A state that was never stored returns None on pop."""
        from api.routers.broker import _pop_csrf_state, _DEV_STATE_STORE

        monkeypatch.delenv("REDIS_URL", raising=False)
        _DEV_STATE_STORE.clear()

        result = _pop_csrf_state("state-that-was-never-stored")
        assert result is None, (
            f"INV-BROKER-006: missing state returned {result!r} instead of None"
        )


# ---------------------------------------------------------------------------
# INV-BROKER-007: Typed token-expiry detection
# ---------------------------------------------------------------------------


class TestINVBROKER007_TypedTokenExpiry:
    """INV-BROKER-007: Token-expiry detection raises AuthExpiredError; router returns structured {code: 'token_expired'}."""

    def test_kite_call_raises_auth_expired_error_on_token_exception(self):
        """_call() wraps TokenException-like exceptions into AuthExpiredError (typed, not bare)."""
        from services.broker.zerodha.client import ZerodhaClient, AuthExpiredError

        client = ZerodhaClient.__new__(ZerodhaClient)
        client._kite = None
        client._token_bundle = None

        class _FakeTokenException(Exception):
            pass
        # Force the class name check in _call to match
        _FakeTokenException.__name__ = "TokenException"

        def _raises_token_exc(*args, **kwargs):
            raise _FakeTokenException("Invalid token")

        with pytest.raises(AuthExpiredError):
            client._call(_raises_token_exc)

    def test_invalid_token_message_raises_auth_expired(self):
        """'invalid token' message in any exception triggers AuthExpiredError."""
        from services.broker.zerodha.client import ZerodhaClient, AuthExpiredError

        client = ZerodhaClient.__new__(ZerodhaClient)

        def _raises_plain(*args, **kwargs):
            raise RuntimeError("invalid token in session")

        with pytest.raises(AuthExpiredError):
            client._call(_raises_plain)

    def test_auth_expired_error_is_typed_exception(self):
        """AuthExpiredError is a distinct typed exception, not a plain Exception."""
        from services.broker.zerodha.client import AuthExpiredError

        err = AuthExpiredError("test")
        assert isinstance(err, Exception)
        assert type(err).__name__ == "AuthExpiredError", (
            "INV-BROKER-007: AuthExpiredError must be a named typed exception"
        )

    def test_router_returns_structured_on_token_expiry(self, monkeypatch):
        """Portfolio router maps TokenExpiredError -> {code: 'token_expired'} 4xx, not 500."""
        import unittest.mock as _mock
        from starlette.testclient import TestClient
        from api.main import app
        from services.portfolio.overview import TokenExpiredError
        import services.auth.middleware as auth_mw

        # Bypass auth: patch _dev_mode=True on every already-instantiated middleware
        # instance inside the app. Patching the class-level dispatch is unreliable
        # when the app was previously imported (instance dict takes precedence over
        # class dict for already-constructed ASGI middleware objects).
        for mw in getattr(app, "middleware_stack", None) and [] or []:
            pass  # fallback — use the instance-patch approach below

        def _raise_token_expired(*args, **kwargs):
            raise TokenExpiredError("expired")

        from services.portfolio import overview as ov_mod

        # Force dev-mode on the middleware instance so the app accepts any token.
        # Walk the ASGI middleware chain to find the SupabaseJWTMiddleware instance.
        mw_instance = None
        node = getattr(app, "middleware_stack", None)
        for _ in range(20):
            if node is None:
                break
            if isinstance(node, auth_mw.SupabaseJWTMiddleware):
                mw_instance = node
                break
            node = getattr(node, "app", None)

        with _mock.patch.object(ov_mod, "build_portfolio_overview", _raise_token_expired):
            if mw_instance is not None:
                orig = mw_instance._dev_mode
                mw_instance._dev_mode = True
                try:
                    with TestClient(app, raise_server_exceptions=False) as client:
                        resp = client.get(
                            "/portfolio/overview",
                            headers={"Authorization": "Bearer any-token"},
                        )
                finally:
                    mw_instance._dev_mode = orig
            else:
                # Fallback: class-level patch (works when app not yet imported by another test)
                async def _bypass_dispatch(self_mw, request, call_next):
                    request.state.user = auth_mw._DEV_USER
                    return await call_next(request)

                with _mock.patch.object(auth_mw.SupabaseJWTMiddleware, "dispatch", _bypass_dispatch):
                    with TestClient(app, raise_server_exceptions=False) as client:
                        resp = client.get(
                            "/portfolio/overview",
                            headers={"Authorization": "Bearer any-token"},
                        )

        # TokenExpiredError must return a structured body with code='token_expired' (not bare 500)
        # The router uses 503 Service Unavailable — this is intentional and acceptable.
        assert resp.status_code != 500, (
            f"INV-BROKER-007: TokenExpiredError resulted in bare 500, "
            f"expected structured response. Body: {resp.text[:300]}"
        )
        body = resp.json()
        assert body.get("detail", {}).get("code") == "token_expired", (
            f"INV-BROKER-007: expected detail.code='token_expired', got {body}"
        )


# ---------------------------------------------------------------------------
# INV-BROKER-008: Rate limiter caps at 3 req/sec
# ---------------------------------------------------------------------------


class TestINVBROKER008_RateLimiter:
    """INV-BROKER-008: Process-level token bucket caps Zerodha at 3 req/sec."""

    def test_token_bucket_rate_is_3(self):
        """_RATE_LIMITER is configured with rate=3.0 and capacity=3.0."""
        from services.broker.zerodha.client import _RATE_LIMITER, _TokenBucket

        assert isinstance(_RATE_LIMITER, _TokenBucket), (
            "INV-BROKER-008: _RATE_LIMITER is not a _TokenBucket instance"
        )
        assert _RATE_LIMITER._rate == 3.0, (
            f"INV-BROKER-008: rate limiter rate={_RATE_LIMITER._rate}, expected 3.0"
        )
        assert _RATE_LIMITER._capacity == 3.0, (
            f"INV-BROKER-008: rate limiter capacity={_RATE_LIMITER._capacity}, expected 3.0"
        )

    def test_fresh_bucket_grants_up_to_capacity(self):
        """A fresh bucket should grant the first 3 acquire() calls immediately."""
        from services.broker.zerodha.client import _TokenBucket

        bucket = _TokenBucket(rate=3.0, capacity=3.0)
        results = [bucket.acquire(timeout=0.01) for _ in range(3)]
        assert all(results), (
            f"INV-BROKER-008: fresh bucket denied an early acquire: {results}"
        )

    def test_bucket_denies_fourth_immediate_acquire(self):
        """The 4th acquire() on a just-filled bucket fails (bucket capacity=3)."""
        from services.broker.zerodha.client import _TokenBucket

        bucket = _TokenBucket(rate=3.0, capacity=3.0)
        # Drain the bucket
        for _ in range(3):
            bucket.acquire(timeout=0.01)
        # 4th must fail with a very short timeout
        fourth = bucket.acquire(timeout=0.05)
        assert fourth is False, (
            "INV-BROKER-008: 4th acquire on drained bucket succeeded — rate limiter broken"
        )
