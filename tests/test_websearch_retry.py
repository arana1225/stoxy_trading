"""Caveat 1 — web_search must retry transient grounding failures (not one-shot fail).

R11 hit a transient Gemini-grounding error and returned "tool unavailable" while
the same session's R1/R6 succeeded. _with_retries retries transient (503/429/
UNAVAILABLE/RESOURCE_EXHAUSTED) with backoff, and surfaces non-transient immediately.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_retries_transient_then_succeeds():
    from services.retrieval.tier3_websearch import _with_retries
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("503 UNAVAILABLE")
        return ["ok"]

    out = _with_retries(flaky, attempts=4, sleep=lambda s: None)
    assert out == ["ok"]
    assert calls["n"] == 3


def test_gives_up_after_attempts():
    from services.retrieval.tier3_websearch import _with_retries
    calls = {"n": 0}

    def always_503():
        calls["n"] += 1
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    with pytest.raises(RuntimeError):
        _with_retries(always_503, attempts=3, sleep=lambda s: None)
    assert calls["n"] == 3


def test_non_transient_raises_immediately():
    from services.retrieval.tier3_websearch import _with_retries
    calls = {"n": 0}

    def bad_request():
        calls["n"] += 1
        raise ValueError("400 invalid argument")

    with pytest.raises(ValueError):
        _with_retries(bad_request, attempts=4, sleep=lambda s: None)
    assert calls["n"] == 1  # not retried
