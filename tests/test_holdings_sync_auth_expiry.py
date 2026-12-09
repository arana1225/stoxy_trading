"""Holdings sync must handle an expired per-user vault token gracefully.

When the user's Zerodha vault token (refreshed only by the OAuth reconnect flow)
expires, the background sync should: detect it, flip the account to 'expired' (so
GET /broker/accounts reports it and the UI prompts reconnect), skip the futile live
Kite call, and stop logging a raw error on every request.

These are hermetic — no network, no real DB (vault DB path is monkeypatched).
"""
from __future__ import annotations

import datetime
import logging
import sqlite3

import pytest

from services.broker.types import TokenBundle


def _bundle(expires_at: datetime.datetime) -> TokenBundle:
    return TokenBundle(
        access_token="tok", public_token=None, broker_user_id="VJL356",
        expires_at=expires_at,
    )


_PAST = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
_FUTURE = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=6)


# --- 1. vault.mark_expired -----------------------------------------------------

def test_mark_expired_flips_status_and_load_returns_none(tmp_path, monkeypatch):
    import services.broker.zerodha.token_vault as tv

    db = tmp_path / "vault.db"
    con = sqlite3.connect(str(db))
    con.execute(
        """CREATE TABLE user_broker_accounts (
            user_id TEXT, broker TEXT, broker_user_id TEXT,
            access_token_enc BLOB, wrapped_dek BLOB, public_token_enc BLOB,
            token_expires_at TEXT, status TEXT, connected_at TEXT
        )"""
    )
    con.execute(
        "INSERT INTO user_broker_accounts VALUES "
        "('u1','zerodha','VJL356', x'00', x'00', NULL, "
        "'2026-05-27T00:30:00+00:00', 'active', '2026-05-25')"
    )
    con.commit()
    con.close()
    monkeypatch.setattr(tv, "_DB_PATH", db)

    tv.ZerodhaTokenVault().mark_expired("u1")

    con = sqlite3.connect(str(db))
    status = con.execute(
        "SELECT status FROM user_broker_accounts WHERE user_id='u1'"
    ).fetchone()[0]
    con.close()
    assert status == "expired"
    # load() filters status='active', so an expired account now yields nothing.
    assert tv.ZerodhaTokenVault().load("u1") is None


# --- 2. _load_active_bundle helper --------------------------------------------

def test_load_active_bundle_returns_valid_bundle(monkeypatch):
    from services.portfolio import sync
    import services.broker.zerodha.token_vault as tv
    from unittest.mock import MagicMock

    monkeypatch.setattr(tv.ZerodhaTokenVault, "load", lambda self, uid: _bundle(_FUTURE))
    spy = MagicMock()
    monkeypatch.setattr(tv.ZerodhaTokenVault, "mark_expired", spy)

    bundle = sync._load_active_bundle("u1")
    assert bundle.access_token == "tok"
    spy.assert_not_called()


def test_load_active_bundle_expired_marks_and_raises(monkeypatch):
    from services.portfolio import sync
    import services.broker.zerodha.token_vault as tv
    from services.broker.zerodha.client import AuthExpiredError
    from unittest.mock import MagicMock

    monkeypatch.setattr(tv.ZerodhaTokenVault, "load", lambda self, uid: _bundle(_PAST))
    spy = MagicMock()
    monkeypatch.setattr(tv.ZerodhaTokenVault, "mark_expired", spy)

    with pytest.raises(AuthExpiredError):
        sync._load_active_bundle("u1")
    spy.assert_called_once_with("u1")


def test_load_active_bundle_missing_raises(monkeypatch):
    from services.portfolio import sync
    import services.broker.zerodha.token_vault as tv
    from services.broker.zerodha.client import AuthExpiredError

    monkeypatch.setattr(tv.ZerodhaTokenVault, "load", lambda self, uid: None)

    with pytest.raises(AuthExpiredError):
        sync._load_active_bundle("u1")


# --- 3. sync_holdings: proactive (expired) skips the live Kite call ------------

def test_sync_holdings_skips_kite_when_token_expired(monkeypatch):
    from services.portfolio import sync
    import services.broker as broker
    import services.broker.zerodha.token_vault as tv
    from services.broker.zerodha.client import AuthExpiredError
    from unittest.mock import MagicMock

    monkeypatch.setattr(sync, "_get_broker_account", lambda uid: {"id": 1})
    monkeypatch.setattr(tv.ZerodhaTokenVault, "load", lambda self, uid: _bundle(_PAST))
    mark = MagicMock()
    monkeypatch.setattr(tv.ZerodhaTokenVault, "mark_expired", mark)
    client_factory = MagicMock()
    monkeypatch.setattr(broker, "get_broker_client", client_factory)

    with pytest.raises(AuthExpiredError):
        sync.sync_holdings("u1")
    mark.assert_called_once_with("u1")
    client_factory.assert_not_called()  # no live Kite call with a dead token


# --- 4. sync_holdings: reactive (token dies during the call) ------------------

def test_sync_holdings_reactive_marks_expired_on_client_authexpired(monkeypatch):
    from services.portfolio import sync
    import services.broker as broker
    import services.broker.zerodha.token_vault as tv
    from services.broker.zerodha.client import AuthExpiredError
    from unittest.mock import MagicMock

    monkeypatch.setattr(sync, "_get_broker_account", lambda uid: {"id": 1})
    monkeypatch.setattr(tv.ZerodhaTokenVault, "load", lambda self, uid: _bundle(_FUTURE))
    mark = MagicMock()
    monkeypatch.setattr(tv.ZerodhaTokenVault, "mark_expired", mark)

    client = MagicMock()
    client.get_holdings.side_effect = AuthExpiredError("token died mid-call")
    monkeypatch.setattr(broker, "get_broker_client", lambda *a, **k: client)

    with pytest.raises(AuthExpiredError):
        sync.sync_holdings("u1")
    mark.assert_called_once_with("u1")


# --- 5. _bg_sync_holdings: quiet on AuthExpiredError --------------------------

def test_bg_sync_holdings_logs_info_not_warning_on_authexpired(monkeypatch, caplog):
    from api.routers import portfolio
    from services.portfolio import sync
    from services.broker.zerodha.client import AuthExpiredError

    def _raise(uid):
        raise AuthExpiredError("expired")

    monkeypatch.setattr(sync, "sync_holdings", _raise)

    with caplog.at_level(logging.INFO, logger="api.routers.portfolio"):
        portfolio._bg_sync_holdings("u1")

    msgs = [r.getMessage() for r in caplog.records]
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert not any("Background holdings sync failed" in m for m in msgs), (
        "expired token must not be logged as a failure"
    )
    assert not warnings, f"expired token should be INFO, not WARNING: {[r.getMessage() for r in warnings]}"
    assert any("expired" in m.lower() or "reconnect" in m.lower() for m in msgs)


# --- 6. _bg_sync_holdings: quiet when NO active broker (never/expired-not-reconnected) ---

def test_bg_sync_holdings_logs_info_not_warning_on_no_active_broker(monkeypatch, caplog):
    """No active broker (never connected, or connected-then-expired) is an expected
    state — not a failure. It must be INFO, not a WARNING 'failed' spam on every poll.
    """
    from api.routers import portfolio
    from services.portfolio import sync
    from services.portfolio.sync import NoActiveBrokerError

    def _raise(uid):
        raise NoActiveBrokerError(f"No active broker account for user_id={uid!r}")

    monkeypatch.setattr(sync, "sync_holdings", _raise)

    with caplog.at_level(logging.INFO, logger="api.routers.portfolio"):
        portfolio._bg_sync_holdings("u1")

    msgs = [r.getMessage() for r in caplog.records]
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert not any("Background holdings sync failed" in m for m in msgs), (
        "no active broker is expected, not a failure"
    )
    assert not warnings, f"no-active-broker should be INFO, not WARNING: {[r.getMessage() for r in warnings]}"
    assert any("broker" in m.lower() for m in msgs)
