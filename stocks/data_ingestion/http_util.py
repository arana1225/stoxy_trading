"""
Hardened HTTP fetch discipline for scrape/API ingestion — Z02 permanent fix.

Screener.in and NSE both throttle aggressively and NSE requires an anti-bot
cookie warmup. polite_get centralises that discipline so every ingestion path
(Screener ratios, NSE official results) is robust to transient throttling instead
of failing on the first 429/timeout:

  * optional cookie warmup (GET the homepage once to seed cookies, NSE-style);
  * retry with EXPONENTIAL backoff on transient failures (timeouts, 429, 5xx);
  * NO retry on permanent client errors (e.g. 404) — pointless and rude.

Public API:
    polite_get(session, url, *, headers=None, warmup_url=None, max_retries=3,
               base_delay=2.0, timeout=15, retry_statuses=(429,500,502,503,504),
               sleep=time.sleep) -> requests.Response
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Optional, Sequence

import requests

logger = logging.getLogger("stoxy.http_util")

_DEFAULT_RETRY_STATUSES = (429, 500, 502, 503, 504)


def polite_get(
    session: requests.Session,
    url: str,
    *,
    headers: Optional[dict] = None,
    warmup_url: Optional[str] = None,
    max_retries: int = 3,
    base_delay: float = 2.0,
    timeout: float = 15,
    retry_statuses: Sequence[int] = _DEFAULT_RETRY_STATUSES,
    sleep: Callable[[float], None] = time.sleep,
) -> requests.Response:
    """GET ``url`` politely, with cookie warmup + exponential backoff.

    Retries transient failures (network exceptions and ``retry_statuses``) up to
    ``max_retries`` times with delays base_delay, 2·base_delay, 4·base_delay, …
    Returns the response on success or a non-retryable status; raises the last
    network exception if all attempts fail.
    """
    # Cookie warmup — only when the session has no cookies yet (NSE anti-bot).
    if warmup_url and not session.cookies:
        try:
            session.get(warmup_url, headers=headers, timeout=timeout)
        except requests.exceptions.RequestException as exc:
            logger.debug("polite_get warmup(%s) failed (continuing): %s", warmup_url, exc)

    last_exc: Optional[Exception] = None
    for attempt in range(max_retries):
        try:
            resp = session.get(url, headers=headers, timeout=timeout)
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            logger.debug("polite_get(%s) attempt %d raised %s", url, attempt + 1, exc)
        else:
            if resp.status_code not in retry_statuses:
                return resp  # success or permanent error — caller handles status
            last_exc = requests.exceptions.HTTPError(
                f"{resp.status_code} for {url}", response=resp
            )
            logger.debug("polite_get(%s) attempt %d → HTTP %s", url, attempt + 1, resp.status_code)

        if attempt < max_retries - 1:
            sleep(base_delay * (2 ** attempt))

    assert last_exc is not None
    raise last_exc
