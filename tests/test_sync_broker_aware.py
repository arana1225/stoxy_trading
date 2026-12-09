"""Portfolio sync must route to the user's ACTIVE broker, not hardcode Zerodha.

Groww connects via credentials and auto-refreshes; Zerodha/Upstox reconnect.
These tests pin the routing without touching the network or a real vault.
The existing Zerodha tests in tests/test_holdings_sync_auth_expiry.py are the
regression net — they must stay green after this refactor.
"""
from __future__ import annotations

import datetime
import sqlite3

import pytest

from services.broker.types import Holding, TokenBundle

_FUTURE = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=6)


def test_get_broker_account_returns_active_broker_when_unspecified(tmp_path, monkeypatch):
    from services.portfolio import sync

    db = tmp_path / "s.db"
    con = sqlite3.connect(str(db))
    con.execute(
        "CREATE TABLE user_broker_accounts "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, broker TEXT, status TEXT, connected_at TEXT)"
    )
    con.execute(
        "INSERT INTO user_broker_accounts (user_id, broker, status, connected_at) "
        "VALUES ('u1','groww','active','2026-07-01')"
    )
    con.commit()
    con.close()
    monkeypatch.setattr(sync, "_DB_PATH", db)

    acc = sync._get_broker_account("u1")
    assert acc["broker"] == "groww"
    assert acc["status"] == "active"


def test_load_active_bundle_groww_uses_load_or_refresh(monkeypatch):
    from services.portfolio import sync
    import services.broker.groww.token_vault as gtv

    monkeypatch.setattr(
        gtv.GrowwTokenVault, "load_or_refresh",
        lambda self, uid: TokenBundle("gtok", None, "s", _FUTURE),
    )
    bundle = sync._load_active_bundle("u1", "groww")
    assert bundle.access_token == "gtok"


def test_load_active_bundle_groww_none_raises_authexpired(monkeypatch):
    from services.portfolio import sync
    import services.broker.groww.token_vault as gtv
    from services.broker.zerodha.client import AuthExpiredError

    monkeypatch.setattr(gtv.GrowwTokenVault, "load_or_refresh", lambda self, uid: None)
    with pytest.raises(AuthExpiredError):
        sync._load_active_bundle("u1", "groww")


def test_sync_holdings_routes_to_active_broker(monkeypatch):
    from services.portfolio import sync
    import services.broker as broker
    from unittest.mock import MagicMock

    monkeypatch.setattr(sync, "_get_broker_account", lambda uid: {"id": 7, "broker": "groww"})
    monkeypatch.setattr(sync, "_load_active_bundle", lambda uid, brk=None: "BUNDLE")

    captured: dict = {}
    fake_client = MagicMock()
    fake_client.get_holdings.return_value = [
        Holding("RELIANCE", "NSE", "INE002A01018", 10, 2500.0, 0.0, 0.0, 0.0, "RELIANCE"),
    ]

    def factory(brk, bundle):
        captured["broker"] = brk
        captured["bundle"] = bundle
        return fake_client

    monkeypatch.setattr(broker, "get_broker_client", factory)
    monkeypatch.setattr(sync, "_write_snapshot", lambda *a, **k: None)
    monkeypatch.setattr(sync, "_update_last_synced", lambda *a, **k: None)
    monkeypatch.setattr(sync, "_cache_set", lambda *a, **k: None)
    monkeypatch.setattr(sync, "_start_bg_classify", lambda *a, **k: None)

    rows = sync.sync_holdings("u1")
    assert captured["broker"] == "groww"
    assert captured["bundle"] == "BUNDLE"
    assert rows[0]["symbol"] == "RELIANCE"


def test_sync_holdings_reactive_marks_groww_expired_on_authexpired(monkeypatch):
    from services.portfolio import sync
    import services.broker as broker
    import services.broker.groww.token_vault as gtv
    from services.broker.zerodha.client import AuthExpiredError
    from unittest.mock import MagicMock

    monkeypatch.setattr(sync, "_get_broker_account", lambda uid: {"id": 1, "broker": "groww"})
    monkeypatch.setattr(sync, "_load_active_bundle", lambda uid, brk=None: "BUNDLE")

    client = MagicMock()
    client.get_holdings.side_effect = AuthExpiredError("groww token died mid-call")
    monkeypatch.setattr(broker, "get_broker_client", lambda *a, **k: client)

    mark = MagicMock()
    monkeypatch.setattr(gtv.GrowwTokenVault, "mark_expired", mark)

    with pytest.raises(AuthExpiredError):
        sync.sync_holdings("u1")
    mark.assert_called_once_with("u1")
