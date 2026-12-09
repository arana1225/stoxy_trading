"""Deployment probe contract for /health and /health/live.

These endpoints are consumed by orchestrators (Docker HEALTHCHECK, Kubernetes,
Render/Railway), so the contract is load-bearing:
  * both answer WITHOUT authentication, before any credential is configured;
  * /health returns 503 — not 200, not 500 — when the database is unreachable,
    so a broken instance is pulled out of rotation instead of serving errors;
  * no response ever leaks a DSN, key, or secret value.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytestmark = [pytest.mark.integration]


@pytest.fixture(scope="module")
def client():
    from api.main import app
    return TestClient(app)


def test_liveness_needs_no_auth(client):
    r = client.get("/health/live")
    assert r.status_code == 200
    assert r.json()["status"] == "alive"


def test_health_needs_no_auth(client):
    """No Authorization header — must not 401."""
    r = client.get("/health")
    assert r.status_code != 401, "probe endpoint must bypass JWT middleware"
    assert r.status_code in (200, 503)


def test_health_reports_database_and_config(client):
    body = client.get("/health").json()
    assert body["service"] == "stoxy-api"
    assert "uptime_seconds" in body

    db = body["checks"]["database"]
    assert db["status"] in ("up", "down")
    if db["status"] == "up":
        assert db["backend"] in ("sqlite", "postgres")
        assert isinstance(db["latency_ms"], (int, float))

    # Config flags are booleans only — never the underlying values.
    for key, val in body["checks"]["config"].items():
        assert isinstance(val, bool), f"{key} must be a bool, got {type(val)}"


def test_health_returns_503_when_database_down(client, monkeypatch):
    """A dead DB must mark the instance NOT ready."""
    import api.routers.health as health_mod

    monkeypatch.setattr(
        health_mod,
        "_check_database",
        lambda: {"status": "down", "error": "OperationalError"},
    )
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["status"] == "degraded"


def test_health_never_leaks_secret_values(client):
    """The payload must not echo any configured secret."""
    import os

    raw = client.get("/health").text
    for var in (
        "SUPABASE_JWT_SECRET", "SUPABASE_SERVICE_KEY", "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY", "STOXY_KITE_API_SECRET", "VAULT_DEV_KEY", "DATABASE_URL",
    ):
        val = (os.getenv(var) or "").strip()
        if len(val) > 8:  # ignore empty / trivial placeholder values
            assert val not in raw, f"{var} value leaked into /health response"
