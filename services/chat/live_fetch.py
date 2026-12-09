"""Phase 6 — Live-Fetch Arm (replaces LiveFetchStub from Phase 3).

Vetted-whitelist + Redis-TTL + per-session-budget live fetch.
Activated in Phase 6 (§5). Implements the constraints from §3.4 and §3.8.

Invariants enforced here:
  - Whitelist-only: every outbound request URL is validated by WhitelistEnforcer
    before any network call.  A non-whitelisted URL is silently skipped (logged
    as error) — never fetched.
  - TTL cache: FetchCache wraps Redis (degrades to in-process dict).  One real
    fetch per (ticker, TTL window).
  - Per-session budget: SessionBudget caps fetches per session_id to prevent
    runaway cost or rate-limit violations.
  - Privacy: LiveFetchArm.fetch() accepts only (tickers, query, session_id).
    There is no holdings parameter — portfolio data cannot enter here by design.

Source set (§3.4):
  - NSE corporate announcements API (primary)
  - BSE corporate filings list (secondary, planned)
  - Curated news outlets via the same whitelist (future extension)

Public API
----------
    LiveFetchArm.fetch(tickers, query, session_id=None) -> dict
        Returns: {
            "stub":       False,
            "results":    list[dict],   # each: {url, title, snippet, ticker, fetched_at, source}
            "cache_hits": int,
            "live_hits":  int,
        }

    WhitelistEnforcer.validate(url: str) -> bool
    is_whitelisted(url: str) -> bool
    FetchCache(backend="redis"|"in_process")
"""
from __future__ import annotations

import datetime
import json
import logging
import time
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger("stoxy.chat.live_fetch")

# ---------------------------------------------------------------------------
# Vetted domain whitelist (§3.4)
# ---------------------------------------------------------------------------

WHITELISTED_DOMAINS: frozenset[str] = frozenset({
    "nseindia.com",
    "bseindia.com",
    "rbi.org.in",
    "sebi.gov.in",
    "business-standard.com",
    "livemint.com",
    "thehindubusinessline.com",
    "reuters.com",
    "economictimes.indiatimes.com",
    "financialexpress.com",
    "moneycontrol.com",
})


class WhitelistEnforcer:
    """Validate outbound URLs against the vetted domain whitelist (§3.4).

    A URL is whitelisted when its host (after stripping subdomains) matches an
    entry in WHITELISTED_DOMAINS.  Example: www.nseindia.com → nseindia.com ✓.
    """

    @staticmethod
    def validate(url: str) -> bool:
        """Return True when the URL's domain is whitelisted, False otherwise.

        Never raises — callers receive a bool and act accordingly.
        """
        try:
            host = urlparse(url).hostname or ""
            parts = host.lower().split(".")
            # Walk from right to left: check registered domain (last 2 parts, then 3, …)
            for i in range(max(0, len(parts) - 1), -1, -1):
                candidate = ".".join(parts[i:])
                if candidate in WHITELISTED_DOMAINS:
                    return True
            return False
        except Exception:
            return False


def is_whitelisted(url: str) -> bool:
    """Convenience wrapper around WhitelistEnforcer.validate."""
    return WhitelistEnforcer.validate(url)


# ---------------------------------------------------------------------------
# TTL cache
# ---------------------------------------------------------------------------

_TTL_MARKET_HOURS = 600   # 10 min during market hours
_TTL_OFF_HOURS = 1800     # 30 min off-hours


class FetchCache:
    """Redis-backed TTL cache for live-fetch results.

    Degrades gracefully to an in-process dict when Redis is unavailable or
    when ``backend="in_process"`` is passed (used in tests and dev).

    Cache key: ``"live_fetch:{TICKER_UPPER}"``
    """

    def __init__(self, backend: str = "redis") -> None:
        self._backend = backend
        # In-process store: {ticker_upper: (value, expires_at_monotonic)}
        self._store: dict[str, tuple[list, float]] = {}
        self._r = self._connect_redis() if backend == "redis" else None

    def _connect_redis(self):
        import os
        url = os.getenv("REDIS_URL", "")
        if not url:
            return None
        try:
            import redis  # type: ignore[import]
            return redis.from_url(url, decode_responses=True)
        except Exception as exc:
            logger.debug("live_fetch.FetchCache: Redis unavailable: %s", exc)
            return None

    def _key(self, ticker: str) -> str:
        return f"live_fetch:{ticker.upper()}"

    def get(self, ticker: str) -> Optional[list]:
        """Return cached results or None if missing / expired."""
        t_upper = ticker.upper()
        if self._backend == "redis" and self._r is not None:
            try:
                raw = self._r.get(self._key(ticker))
                return json.loads(raw) if raw else None
            except Exception as exc:
                logger.debug("FetchCache.get: Redis error: %s", exc)

        # In-process fallback
        entry = self._store.get(t_upper)
        if entry is None:
            return None
        value, expires_at = entry
        if time.monotonic() > expires_at:
            del self._store[t_upper]
            return None
        return value

    def set(self, ticker: str, results: list, ttl: int) -> None:
        """Cache results with the given TTL (seconds)."""
        t_upper = ticker.upper()
        if self._backend == "redis" and self._r is not None:
            try:
                self._r.setex(self._key(ticker), max(ttl, 1), json.dumps(results))
                return
            except Exception as exc:
                logger.debug("FetchCache.set: Redis error: %s", exc)

        # In-process fallback
        self._store[t_upper] = (results, time.monotonic() + max(ttl, 0))


# ---------------------------------------------------------------------------
# Per-session fetch budget (§3.8 guard 3)
# ---------------------------------------------------------------------------

_MAX_FETCHES_PER_SESSION = 10
_BUDGET_WINDOW_S = 60  # rolling 60-second window


class SessionBudget:
    """Cap fetches per session_id within a rolling window.

    In-process dict — sufficient for single-worker.  Multi-worker production
    needs a Redis-backed counter (same upgrade path as portfolio/sync.py).
    """

    def __init__(self) -> None:
        self._log: dict[str, list[float]] = {}

    def _prune(self, sid: str) -> None:
        cutoff = time.monotonic() - _BUDGET_WINDOW_S
        self._log[sid] = [t for t in self._log.get(sid, []) if t > cutoff]

    def allow(self, sid: str) -> bool:
        self._prune(sid)
        return len(self._log.get(sid, [])) < _MAX_FETCHES_PER_SESSION

    def record(self, sid: str) -> None:
        self._prune(sid)
        self._log.setdefault(sid, []).append(time.monotonic())


_shared_budget = SessionBudget()

# ---------------------------------------------------------------------------
# NSE fetch helpers
# ---------------------------------------------------------------------------

_NSE_BASE = "https://www.nseindia.com"
_NSE_CORP_ANN = (
    _NSE_BASE
    + "/api/corp-info?symbol={symbol}&corpType=announcements&market=equities"
)
_NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; Stoxy/1.0; +https://stoxy.in/bot)",
    "Accept": "application/json, text/plain, */*",
    "Referer": _NSE_BASE,
}


def _warm_nse_session(session) -> None:
    """Acquire NSE session cookies (required for the data APIs)."""
    try:
        session.get(_NSE_BASE, headers=_NSE_HEADERS, timeout=5)
    except Exception as exc:
        logger.debug("live_fetch: NSE session warm-up failed (continuing): %s", exc)


def _nse_fetch_announcements(ticker: str, session) -> list[dict]:
    """Fetch latest corporate announcements for `ticker` from NSE.

    Returns up to 5 structured announcement dicts, or [] on any error.
    The URL is whitelist-validated before the request is made.
    """
    url = _NSE_CORP_ANN.format(symbol=ticker.upper())

    # Hard whitelist check before every outbound request
    if not WhitelistEnforcer.validate(url):
        logger.error("live_fetch: _nse_fetch_announcements: URL blocked by whitelist: %s", url)
        return []

    try:
        resp = session.get(url, headers=_NSE_HEADERS, timeout=8)
        if resp.status_code != 200:
            logger.debug(
                "live_fetch: NSE announcements %s → HTTP %d", ticker, resp.status_code
            )
            return []

        try:
            data = resp.json()
        except Exception:
            logger.debug("live_fetch: NSE response not JSON for %s", ticker)
            return []

        items = data.get("data", []) if isinstance(data, dict) else (data or [])
        fetched_at = datetime.datetime.utcnow().isoformat() + "Z"
        return [
            {
                "url": url,
                "title": item.get("an_type", "Corporate Announcement"),
                "snippet": (item.get("an_desc") or "")[:300],
                "ticker": ticker.upper(),
                "published": item.get("sort_date", ""),
                "source": "nseindia.com",
                "fetched_at": fetched_at,
            }
            for item in (items or [])[:5]
        ]
    except Exception as exc:
        logger.warning("live_fetch: NSE announcements for %s failed: %s", ticker, exc)
        return []


# ---------------------------------------------------------------------------
# LiveFetchArm — public API
# ---------------------------------------------------------------------------

class LiveFetchArm:
    """Phase 6 live-fetch arm — replaces LiveFetchStub from Phase 3.

    Fetches from vetted sources for FRESH or abnormal-state queries.
    Results are cached in Redis (or in-process) with a market-hours-aware TTL.

    Args:
        cache_backend: "redis" (default in production) or "in_process" (tests/dev).
    """

    def __init__(self, cache_backend: str = "redis") -> None:
        self._cache = FetchCache(backend=cache_backend)
        self._budget = _shared_budget

    def fetch(
        self,
        tickers: list[str],
        query: str,
        session_id: Optional[str] = None,
        trace_id: Optional[str] = None,
    ) -> dict:
        """Fetch fresh context from vetted sources for the given tickers.

        Privacy: this method has no holdings parameter. Portfolio data must
        never reach this layer — personalization happens post-retrieval in compose.

        Args:
            tickers:    NSE ticker symbols to fetch context for.
            query:      Natural-language query (used for logging only; never
                        sent to an external service).
            session_id: Caller-scoped ID used for the per-session rate limiter.
            trace_id:   Per-request correlation ID propagated from the orchestrator.

        Returns:
            {
                "stub":       False,
                "results":    list[dict],
                "cache_hits": int,
                "live_hits":  int,
            }
        """
        sid = session_id or "anonymous"

        if not self._budget.allow(sid):
            logger.warning(
                "live_fetch: session budget exhausted sid=%s — returning empty", sid
            )
            return {"stub": False, "results": [], "cache_hits": 0, "live_hits": 0}

        all_results: list[dict] = []
        cache_hits = 0
        live_hits = 0

        import requests
        nse_session = requests.Session()
        _warm_nse_session(nse_session)

        try:
            from services.chat.freshness_router import is_market_closed as _market_closed
            off_hours = _market_closed()
        except Exception:
            off_hours = False
        ttl = _TTL_OFF_HOURS if off_hours else _TTL_MARKET_HOURS

        for ticker in tickers:
            cached = self._cache.get(ticker)
            if cached is not None:
                logger.debug("live_fetch: cache HIT ticker=%s", ticker)
                all_results.extend(cached)
                cache_hits += 1
                continue

            logger.debug("live_fetch: cache MISS — fetching NSE for ticker=%s", ticker)
            items = _nse_fetch_announcements(ticker, nse_session)
            self._cache.set(ticker, items, ttl=ttl)
            all_results.extend(items)
            if items:
                live_hits += 1

        self._budget.record(sid)

        logger.debug(
            "live_fetch: done trace_id=%s tickers=%s cache_hits=%d live_hits=%d results=%d",
            trace_id, tickers, cache_hits, live_hits, len(all_results),
        )
        return {
            "stub": False,
            "results": all_results,
            "cache_hits": cache_hits,
            "live_hits": live_hits,
        }
