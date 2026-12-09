"""Hardened HTTP fetch — session warmup + exponential backoff (Z02 permanent fix).

Screener.in and NSE both throttle aggressively (we got rate-limited mid-session).
polite_get centralises the discipline every scrape path needs: a cookie warmup
(NSE sets anti-bot cookies on the homepage first), retry-with-exponential-backoff
on transient failures (timeouts, 429/5xx), and NO retry on permanent client
errors (404). Hermetic — fake session, injected sleep; no network.
"""
from __future__ import annotations

import pytest

from stocks.data_ingestion.http_util import polite_get


class _Resp:
    def __init__(self, status_code):
        self.status_code = status_code


class _FakeSession:
    def __init__(self, behaviours):
        # behaviours: list of either an int status_code or an Exception to raise
        self._b = list(behaviours)
        self.calls = []          # urls requested, in order
        self.cookies = {}        # mimic requests.Session.cookies truthiness

    def get(self, url, **kwargs):
        self.calls.append(url)
        if not self._b:
            return _Resp(200)
        nxt = self._b.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return _Resp(nxt)


def _no_sleep(_):
    pass


def test_returns_response_on_first_success():
    sess = _FakeSession([200])
    sleeps = []
    resp = polite_get(sess, "http://x/data", sleep=sleeps.append)
    assert resp.status_code == 200
    assert sleeps == []           # no backoff needed
    assert sess.calls == ["http://x/data"]


def test_retries_on_timeout_then_succeeds():
    import requests
    sess = _FakeSession([requests.exceptions.ConnectTimeout(), 200])
    sleeps = []
    resp = polite_get(sess, "http://x/data", max_retries=3, base_delay=2.0, sleep=sleeps.append)
    assert resp.status_code == 200
    assert len(sleeps) == 1        # one backoff before the retry


def test_retries_on_429_then_succeeds():
    sess = _FakeSession([429, 200])
    sleeps = []
    resp = polite_get(sess, "http://x/data", sleep=sleeps.append)
    assert resp.status_code == 200
    assert len(sleeps) == 1


def test_backoff_is_exponential():
    sess = _FakeSession([503, 503, 200])
    sleeps = []
    polite_get(sess, "http://x/data", max_retries=3, base_delay=2.0, sleep=sleeps.append)
    # 2.0, then 4.0 — strictly increasing exponential.
    assert sleeps == [2.0, 4.0]


def test_no_retry_on_404():
    sess = _FakeSession([404, 200])
    sleeps = []
    resp = polite_get(sess, "http://x/data", sleep=sleeps.append)
    assert resp.status_code == 404   # client error → returned, not retried
    assert sleeps == []
    assert len(sess.calls) == 1


def test_raises_after_exhausting_retries():
    import requests
    sess = _FakeSession([requests.exceptions.ConnectTimeout()] * 5)
    with pytest.raises(requests.exceptions.RequestException):
        polite_get(sess, "http://x/data", max_retries=3, sleep=_no_sleep)


def test_warmup_hits_home_first_when_no_cookies():
    sess = _FakeSession([200, 200])  # warmup, then target
    polite_get(sess, "http://nse/api/x", warmup_url="http://nse/", sleep=_no_sleep)
    assert sess.calls[0] == "http://nse/"
    assert sess.calls[1] == "http://nse/api/x"


def test_warmup_skipped_when_cookies_present():
    sess = _FakeSession([200])
    sess.cookies = {"nsit": "abc"}   # already warmed
    polite_get(sess, "http://nse/api/x", warmup_url="http://nse/", sleep=_no_sleep)
    assert sess.calls == ["http://nse/api/x"]   # no warmup call
