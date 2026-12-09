"""Groww access-token generator — TOTP mode.

Groww is not a redirect-OAuth broker. The daily access token is generated
server-side from the user's API key + TOTP seed via POST /v1/token/api/access.
These tests are hermetic — no network (requests.post is monkeypatched).
"""
from __future__ import annotations

import datetime

from services.broker.types import TokenBundle


def test_totp_matches_rfc6238_sha1_vector():
    """Our stdlib TOTP must match the RFC 6238 SHA1 reference vector."""
    from services.broker.groww.oauth import _totp_now

    # RFC 6238 SHA1: seed ASCII "12345678901234567890" (base32 below), T=59s.
    seed_b32 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert _totp_now(seed_b32, for_time=59, digits=8) == "94287082"
    assert _totp_now(seed_b32, for_time=59, digits=6) == "287082"


def test_totp_tolerates_lowercase_spaced_seed():
    from services.broker.groww.oauth import _totp_now

    spaced = "gezd gnbv gy3t qojq gezd gnbv gy3t qojq"
    assert _totp_now(spaced, for_time=59, digits=8) == "94287082"


def test_generate_totp_builds_correct_request_and_returns_bundle(monkeypatch):
    import requests
    import services.broker.groww.oauth as oauth

    captured: dict = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "token": "GROWW_ACCESS_XYZ",
                "sessionName": "sess-1",
                "expiry": "2099-01-01T06:00:00",
                "isActive": True,
            }

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return FakeResp()

    monkeypatch.setattr(requests, "post", fake_post)

    seed_b32 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    bundle = oauth.GrowwTokenGenerator().generate_totp("APIKEY123", seed_b32)

    assert isinstance(bundle, TokenBundle)
    assert bundle.access_token == "GROWW_ACCESS_XYZ"
    assert bundle.broker_user_id == "sess-1"

    # Request shape (verified contract).
    assert captured["url"] == "https://api.groww.in/v1/token/api/access"
    assert captured["headers"]["Authorization"] == "Bearer APIKEY123"
    assert captured["json"]["key_type"] == "totp"
    assert captured["json"]["totp"].isdigit() and len(captured["json"]["totp"]) == 6

    # The returned access token must be the broker token, never the API key.
    assert bundle.access_token != "APIKEY123"


def test_generate_totp_falls_back_to_next_6am_ist_when_expiry_missing(monkeypatch):
    import requests
    import services.broker.groww.oauth as oauth

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"token": "TOK", "sessionName": "s"}  # no expiry field

    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResp())

    bundle = oauth.GrowwTokenGenerator().generate_totp("K", "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ")
    assert bundle.expires_at.tzinfo is not None
    assert bundle.expires_at > datetime.datetime.now(datetime.timezone.utc)
