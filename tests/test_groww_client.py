"""GrowwClient — REST adapter mapping Groww payloads to broker-neutral DTOs.

Hermetic: the HTTP layer (_get / requests.get) is monkeypatched. Verifies the
holdings/positions mapping against Groww's documented field names, the
authorized request shape, and graceful degradation for endpoints not yet mapped.
"""
from __future__ import annotations

import datetime

import pytest

from services.broker.types import TokenBundle

_FUTURE = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=6)


def _client(token="TOK123"):
    from services.broker.groww.client import GrowwClient

    return GrowwClient(token_bundle=TokenBundle(token, None, "sess", _FUTURE))


def test_headers_require_a_token():
    from services.broker.groww.client import GrowwClient

    with pytest.raises(RuntimeError):
        GrowwClient(token_bundle=None)._headers()


def test_get_builds_authorized_versioned_request(monkeypatch):
    import requests

    c = _client("TOK123")
    captured: dict = {}

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"ok": True}

    def fake_get(url, headers=None, params=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        return R()

    monkeypatch.setattr(requests, "get", fake_get)

    assert c._get("/holdings/user") == {"ok": True}
    assert captured["url"] == "https://api.groww.in/v1/holdings/user"
    assert captured["headers"]["Authorization"] == "Bearer TOK123"
    assert captured["headers"]["X-API-VERSION"] == "1.0"


def test_get_holdings_maps_payload_envelope(monkeypatch):
    c = _client()
    monkeypatch.setattr(
        c, "_get",
        lambda path, params=None: {
            "status": "SUCCESS",
            "payload": {"holdings": [
                {"trading_symbol": "RELIANCE", "isin": "INE002A01018", "quantity": 10, "average_price": 2500.5},
            ]},
        },
    )
    hs = c.get_holdings()
    assert len(hs) == 1
    h = hs[0]
    assert h.symbol == "RELIANCE"
    assert h.tradingsymbol == "RELIANCE"
    assert h.isin == "INE002A01018"
    assert h.quantity == 10
    assert h.avg_price == 2500.5
    assert h.exchange == "NSE"


def test_get_holdings_maps_flat_envelope(monkeypatch):
    c = _client()
    monkeypatch.setattr(
        c, "_get",
        lambda path, params=None: {
            "holdings": [{"trading_symbol": "TCS", "isin": "INE467B01029", "quantity": 5, "average_price": 3900}]
        },
    )
    hs = c.get_holdings()
    assert hs[0].symbol == "TCS"
    assert hs[0].quantity == 5


def test_get_positions_maps(monkeypatch):
    c = _client()
    monkeypatch.setattr(
        c, "_get",
        lambda path, params=None: {
            "payload": {"positions": [
                {"trading_symbol": "INFY", "quantity": 20, "product": "CNC",
                 "credit_price": 1500.0, "debit_price": 1520.0, "net_price": 1500.0, "realised_pnl": 400.0},
            ]}
        },
    )
    ps = c.get_positions()
    assert ps[0].symbol == "INFY"
    assert ps[0].quantity == 20
    assert ps[0].product == "CNC"
    assert ps[0].realised == 400.0


def test_unwired_endpoints_degrade_without_network(monkeypatch):
    c = _client()

    def _boom(*a, **k):
        raise AssertionError("stubbed endpoints must not hit the network")

    monkeypatch.setattr(c, "_get", _boom)
    assert c.get_orders() == []
    assert c.get_trades() == []
    assert c.get_gtts() == []
    assert c.get_margins().available_cash == 0.0


def test_redirect_oauth_methods_not_supported():
    c = _client()
    with pytest.raises(NotImplementedError):
        c.get_oauth_url("state")
    with pytest.raises(NotImplementedError):
        c.exchange_token("code")
