"""HIGH #1 / MEDIUM #3 — web grounding must be wall-clock bounded.

The Gemini grounding call previously had no HTTP timeout and retried 3× — a hung
connection could block a worker thread far past the 60s chat UI budget (the benchmark
2026-06-25 saw web grounding wedge requests). `_with_retries` now enforces a total
deadline: once the cumulative elapsed time would exceed the budget it stops retrying
instead of starting another full-timeout attempt.
"""
from __future__ import annotations

import pytest

import services.retrieval.tier3_websearch as t3

pytestmark = [pytest.mark.unit]


def test_with_retries_stops_at_total_deadline():
    """A persistently-transient call must not burn unbounded attempts: with a 45s
    budget and ~22s per attempt, at most 2 attempts run before the deadline trips."""
    clock = {"t": 0.0}

    def fake_monotonic():
        return clock["t"]

    def fake_sleep(secs):
        clock["t"] += secs

    attempts = {"n": 0}

    def always_transient():
        attempts["n"] += 1
        clock["t"] += 22.0   # each call consumes ~22s (its own HTTP timeout)
        raise RuntimeError("503 UNAVAILABLE")

    with pytest.raises(RuntimeError):
        t3._with_retries(
            always_transient,
            attempts=5,
            sleep=fake_sleep,
            total_budget_s=45.0,
            monotonic=fake_monotonic,
        )
    # 1st attempt (t→22), backoff (t→24), 2nd attempt (t→46) > 45 budget → stop.
    assert attempts["n"] == 2


def test_with_retries_returns_on_success():
    out = t3._with_retries(lambda: "ok", attempts=3)
    assert out == "ok"


def test_with_retries_non_transient_raises_immediately():
    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        t3._with_retries(boom, attempts=3)
    assert calls["n"] == 1   # non-transient → no retry
