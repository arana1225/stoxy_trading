"""Groww token vault — encrypted access token + refresh material, with auto-refresh.

Hermetic: DB path is monkeypatched onto the shared zerodha vault module (whose
_db_conn/_DB_PATH the groww vault reuses); the Groww token generator is
monkeypatched so no network is touched. vault_dev_key provides a per-test key.
"""
from __future__ import annotations

import datetime
import sqlite3

from services.broker.types import TokenBundle

FUTURE = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=6)
PAST = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)


def _make_db(tmp_path):
    db = tmp_path / "vault.db"
    con = sqlite3.connect(str(db))
    con.execute(
        """CREATE TABLE user_broker_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT, broker TEXT, broker_user_id TEXT,
            access_token_enc BLOB, wrapped_dek BLOB, public_token_enc BLOB,
            token_expires_at TEXT, status TEXT, scopes TEXT,
            connected_at TEXT, last_synced_at TEXT, refresh_material_enc BLOB,
            UNIQUE(user_id, broker)
        )"""
    )
    con.commit()
    con.close()
    return db


def _bundle(exp, tok="ACCESS_TOK"):
    return TokenBundle(access_token=tok, public_token=None, broker_user_id="sess-1", expires_at=exp)


def test_store_then_load_roundtrips_access_token(tmp_path, monkeypatch, vault_dev_key):
    import services.broker.zerodha.token_vault as ztv
    from services.broker.groww.token_vault import GrowwTokenVault

    monkeypatch.setattr(ztv, "_DB_PATH", _make_db(tmp_path))

    GrowwTokenVault().store("u1", _bundle(FUTURE), api_key="APIKEY", totp_seed="SEED")
    loaded = GrowwTokenVault().load("u1")
    assert loaded is not None
    assert loaded.access_token == "ACCESS_TOK"
    assert loaded.broker_user_id == "sess-1"


def test_access_token_and_refresh_material_encrypted_at_rest(tmp_path, monkeypatch, vault_dev_key):
    import services.broker.zerodha.token_vault as ztv
    from services.broker.groww.token_vault import GrowwTokenVault

    db = _make_db(tmp_path)
    monkeypatch.setattr(ztv, "_DB_PATH", db)

    GrowwTokenVault().store("u1", _bundle(FUTURE), api_key="APIKEY", totp_seed="SEED_XYZ")

    con = sqlite3.connect(str(db))
    row = con.execute(
        "SELECT access_token_enc, refresh_material_enc FROM user_broker_accounts WHERE user_id='u1'"
    ).fetchone()
    con.close()
    access_blob, refresh_blob = bytes(row[0]), bytes(row[1])
    assert b"ACCESS_TOK" not in access_blob
    assert b"SEED_XYZ" not in refresh_blob
    assert b"APIKEY" not in refresh_blob


def test_load_refresh_material_roundtrips(tmp_path, monkeypatch, vault_dev_key):
    import services.broker.zerodha.token_vault as ztv
    from services.broker.groww.token_vault import GrowwTokenVault

    monkeypatch.setattr(ztv, "_DB_PATH", _make_db(tmp_path))

    GrowwTokenVault().store("u1", _bundle(FUTURE), api_key="APIKEY", totp_seed="SEED")
    assert GrowwTokenVault().load_refresh_material("u1") == {"api_key": "APIKEY", "totp_seed": "SEED"}


def test_load_or_refresh_returns_current_when_token_valid(tmp_path, monkeypatch, vault_dev_key):
    import services.broker.groww.oauth as oauth
    import services.broker.zerodha.token_vault as ztv
    from services.broker.groww.token_vault import GrowwTokenVault

    monkeypatch.setattr(ztv, "_DB_PATH", _make_db(tmp_path))
    GrowwTokenVault().store("u1", _bundle(FUTURE), api_key="APIKEY", totp_seed="SEED")

    def _boom(self, *a, **k):
        raise AssertionError("must not regenerate a still-valid token")

    monkeypatch.setattr(oauth.GrowwTokenGenerator, "generate_totp", _boom)

    assert GrowwTokenVault().load_or_refresh("u1").access_token == "ACCESS_TOK"


def test_load_or_refresh_regenerates_when_expired(tmp_path, monkeypatch, vault_dev_key):
    import services.broker.groww.oauth as oauth
    import services.broker.zerodha.token_vault as ztv
    from services.broker.groww.token_vault import GrowwTokenVault

    monkeypatch.setattr(ztv, "_DB_PATH", _make_db(tmp_path))
    GrowwTokenVault().store("u1", _bundle(PAST), api_key="APIKEY", totp_seed="SEED")

    calls = {}

    def _fake_gen(self, api_key, totp_seed):
        calls["api_key"] = api_key
        calls["totp_seed"] = totp_seed
        return _bundle(FUTURE, tok="NEW_TOK")

    monkeypatch.setattr(oauth.GrowwTokenGenerator, "generate_totp", _fake_gen)

    bundle = GrowwTokenVault().load_or_refresh("u1")
    assert bundle.access_token == "NEW_TOK"
    assert calls == {"api_key": "APIKEY", "totp_seed": "SEED"}
    # New token persisted; refresh material still intact for the next day.
    assert GrowwTokenVault().load("u1").access_token == "NEW_TOK"
    assert GrowwTokenVault().load_refresh_material("u1") == {"api_key": "APIKEY", "totp_seed": "SEED"}


def test_load_or_refresh_none_when_no_account(tmp_path, monkeypatch, vault_dev_key):
    import services.broker.zerodha.token_vault as ztv
    from services.broker.groww.token_vault import GrowwTokenVault

    monkeypatch.setattr(ztv, "_DB_PATH", _make_db(tmp_path))
    assert GrowwTokenVault().load_or_refresh("nobody") is None


def test_revoke_deletes_row(tmp_path, monkeypatch, vault_dev_key):
    import services.broker.zerodha.token_vault as ztv
    from services.broker.groww.token_vault import GrowwTokenVault

    db = _make_db(tmp_path)
    monkeypatch.setattr(ztv, "_DB_PATH", db)
    GrowwTokenVault().store("u1", _bundle(FUTURE), api_key="APIKEY", totp_seed="SEED")

    GrowwTokenVault().revoke("u1")

    con = sqlite3.connect(str(db))
    n = con.execute("SELECT COUNT(*) FROM user_broker_accounts WHERE user_id='u1'").fetchone()[0]
    con.close()
    assert n == 0
