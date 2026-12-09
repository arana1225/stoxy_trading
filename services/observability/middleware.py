"""Request correlation IDs + structured access logging.

Without this, a production failure report ("chat 500'd around 14:30") cannot be
tied to the log lines that explain it. Every request gets an id that appears in
the access log, flows into every log record emitted while handling it, and is
returned on the response as `X-Request-Id` so a user can quote it in a report.

Safety notes:
  * the route TEMPLATE is recorded ("/digest/{symbol}"), never the raw path, so
    metric cardinality stays bounded and user-supplied values stay out of keys;
  * an inbound X-Request-Id is accepted but sanitised — it reaches the logs, so
    it is length-capped and character-restricted rather than trusted verbatim;
  * no query string, header, or body is logged: those carry tokens and holdings.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp

from .metrics import METRICS

logger = logging.getLogger("stoxy.access")

# ContextVar, not threading.local: the event loop interleaves requests across a
# single thread, so only a context-scoped variable isolates them correctly.
_request_id: ContextVar[str] = ContextVar("request_id", default="-")

# Inbound ids are attacker-controllable and land in log lines; allow only an
# opaque token shape and cap the length to keep log forging/flooding out.
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def get_request_id() -> str:
    """Correlation id of the in-flight request, or '-' outside a request."""
    return _request_id.get()


class RequestIdLogFilter(logging.Filter):
    """Attach `request_id` to every record so formatters can include it."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id()  # type: ignore[attr-defined]
        return True


def _route_template(request: Request) -> str:
    """Matched route pattern, e.g. '/digest/{symbol}'.

    `scope["route"]` is set by Starlette's router, which runs INSIDE this
    middleware — so after `call_next` it is usually populated, but on some
    paths (early rejection, mounted sub-apps) it is not. When it is missing we
    re-match the path against the app's routes rather than fall back to the raw
    URL: a literal path would put user-supplied values (symbols, user ids) into
    metric keys and let a scanner hitting random URLs explode cardinality.

    Anything genuinely unroutable collapses to a single '<unmatched>' key.
    """
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path:
        return path

    app = request.scope.get("app")
    routes = getattr(app, "routes", None) or []
    for candidate in routes:
        template = getattr(candidate, "path", None)
        matcher = getattr(candidate, "matches", None)
        if not template or matcher is None:
            continue
        try:
            match, _ = matcher(request.scope)
        except Exception:
            continue
        # Match.NONE == 0; any partial/full match gives us the template.
        if match and getattr(match, "value", match) != 0:
            return template
    return "<unmatched>"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assign a request id, time the request, log it, and record metrics."""

    def __init__(self, app: ASGIApp, *, slow_request_ms: float = 1000.0) -> None:
        super().__init__(app)
        self._slow_ms = slow_request_ms

    async def dispatch(self, request: Request, call_next):
        inbound = request.headers.get("x-request-id", "")
        rid = inbound if _SAFE_ID.match(inbound) else uuid.uuid4().hex[:16]
        token = _request_id.set(rid)

        started = time.perf_counter()
        status = 500  # if the handler raises, the request did fail with a 5xx
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-Id"] = rid
            return response
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            route = _route_template(request)
            METRICS.observe(route, request.method, status, duration_ms)

            # Health probes fire constantly; logging them buries real traffic.
            if route not in ("/health", "/health/live"):
                level = logging.WARNING if (
                    status >= 500 or duration_ms >= self._slow_ms
                ) else logging.INFO
                # The request id is supplied by RequestIdLogFilter and rendered
                # by the formatter, so it is deliberately not repeated here.
                logger.log(
                    level,
                    '%s %s status=%d duration_ms=%.1f',
                    request.method, route, status, duration_ms,
                )
            _request_id.reset(token)
