"""Request correlation, access logging, and runtime metrics.

Guarantees worth pinning:
  * every response carries an X-Request-Id a user can quote in a bug report;
  * an inbound id is honoured (distributed tracing) but sanitised, because it
    lands in log lines and is attacker-controllable;
  * metric keys are route TEMPLATES, so a scanner hitting random paths cannot
    explode cardinality and no user-supplied value becomes a key;
  * auth-rejected requests are still observed — the middleware must wrap auth.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytestmark = [pytest.mark.integration]


@pytest.fixture(scope="module")
def client():
    from api.main import app
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clean_metrics():
    from services.observability import METRICS
    METRICS.reset()
    yield


def test_response_carries_request_id(client):
    r = client.get("/health/live")
    rid = r.headers.get("X-Request-Id")
    assert rid and rid != "-"


def test_each_request_gets_a_distinct_id(client):
    a = client.get("/health/live").headers["X-Request-Id"]
    b = client.get("/health/live").headers["X-Request-Id"]
    assert a != b


def test_inbound_request_id_is_propagated(client):
    r = client.get("/health/live", headers={"X-Request-Id": "trace-abc-123"})
    assert r.headers["X-Request-Id"] == "trace-abc-123"


@pytest.mark.parametrize("bad", [
    "has spaces",
    "a" * 200,                    # over the length cap
    "line\ninjection",            # would forge a log line
    "semi;colon&amp;",
])
def test_unsafe_inbound_request_id_is_replaced(client, bad):
    """A malformed/hostile inbound id must never reach the logs verbatim."""
    rid = client.get("/health/live", headers={"X-Request-Id": bad}).headers["X-Request-Id"]
    assert rid != bad
    assert len(rid) <= 64
    assert "\n" not in rid and " " not in rid


def test_metrics_record_route_template_not_raw_path(client):
    """Keys must be templates so user values never become metric keys."""
    from services.observability import snapshot

    client.get("/digest/RELIANCE")
    routes = snapshot()["routes"]
    assert not any("RELIANCE" in k for k in routes), routes
    assert any("{symbol}" in k for k in routes), routes


def test_unmatched_paths_collapse_to_one_key(client):
    """A scanner hitting random URLs must not grow the metric set per URL."""
    from services.observability import snapshot

    for p in ("/nope-one", "/nope-two", "/nope-three"):
        client.get(p)
    routes = snapshot()["routes"]
    unmatched = [k for k in routes if "<unmatched>" in k]
    assert len(unmatched) == 1
    assert routes[unmatched[0]]["requests"] == 3


def test_metrics_count_requests_and_latency(client):
    from services.observability import snapshot

    for _ in range(3):
        client.get("/health/live")
    snap = snapshot()
    key = next(k for k in snap["routes"] if "/health/live" in k)
    entry = snap["routes"][key]
    assert entry["requests"] == 3
    assert entry["errors_5xx"] == 0
    assert entry["p50_ms"] is not None and entry["p50_ms"] >= 0
    assert snap["total_requests"] >= 3


def test_auth_rejected_requests_are_still_observed(client, monkeypatch):
    """Observability must wrap auth, or 401 floods would be invisible."""
    from services.observability import snapshot

    monkeypatch.setenv("SUPABASE_JWT_SECRET", "non-bypass-secret-xyz987")
    r = client.get("/portfolio/holdings")
    assert r.status_code == 401
    assert r.headers.get("X-Request-Id")
    assert snapshot()["status_counts"].get(401, 0) >= 1


def test_latency_window_is_bounded(client):
    """Sustained traffic must not grow memory without bound."""
    from services.observability.metrics import _MAX_SAMPLES, METRICS

    for _ in range(_MAX_SAMPLES + 50):
        METRICS.observe("/x", "GET", 200, 1.0)
    assert len(METRICS._latency["GET /x"]) <= _MAX_SAMPLES
