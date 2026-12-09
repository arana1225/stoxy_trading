"""Liveness and readiness endpoints for deployment probes.

`/health` is exempt from JWT verification (see services/auth/middleware.py), so
an orchestrator can probe it before any credential is configured.

Honest by design: every field is measured at request time. A hardcoded
"everything is fine" healthcheck is worse than none, because a load balancer
will keep routing traffic to an instance that cannot serve.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict

from fastapi import APIRouter, Response
from sqlalchemy import text

logger = logging.getLogger("stoxy.health")

router = APIRouter(tags=["Health"])

_STARTED_AT = time.time()


def _check_database() -> Dict[str, Any]:
    """Round-trip a trivial query. Reports the backend without leaking the DSN."""
    try:
        from services.db.session import DATABASE_URL, engine

        backend = "postgres" if DATABASE_URL.startswith("postgresql") else "sqlite"
        started = time.perf_counter()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {
            "status": "up",
            "backend": backend,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    except Exception as exc:
        # Never echo the exception verbatim — a DSN with credentials can appear
        # in SQLAlchemy connection errors.
        logger.warning("health: database check failed: %s", type(exc).__name__)
        return {"status": "down", "error": type(exc).__name__}


@router.get("/health")
def health(response: Response) -> Dict[str, Any]:
    """Readiness probe. 200 when able to serve, 503 when not.

    The database is the only hard dependency: without it the portfolio, chat
    and journal routes cannot answer. LLM and broker credentials are reported
    for operator visibility but are deliberately NOT readiness conditions —
    the app is designed to degrade gracefully without them.
    """
    db = _check_database()

    checks: Dict[str, Any] = {
        "database": db,
        # Configuration visibility, not health. Booleans only, never values.
        "config": {
            "llm_configured": bool(
                os.getenv("ANTHROPIC_API_KEY") or os.getenv("GEMINI_API_KEY")
            ),
            "broker_configured": bool(os.getenv("STOXY_KITE_API_KEY")),
            "auth_enforced": bool(
                (os.getenv("SUPABASE_JWT_SECRET") or "").strip()
                not in ("", "your-jwt-secret")
            ),
            "beta_open": os.getenv("STOXY_BETA_OPEN", "").lower() in {"1", "true", "yes"},
        },
    }

    ready = db["status"] == "up"
    if not ready:
        response.status_code = 503

    return {
        "status": "ok" if ready else "degraded",
        "service": "stoxy-api",
        "version": "1.0.0",
        "uptime_seconds": round(time.time() - _STARTED_AT, 1),
        "checks": checks,
    }


@router.get("/health/live")
def liveness() -> Dict[str, str]:
    """Liveness probe — process is up and the event loop is responsive.

    Deliberately dependency-free: a liveness failure should mean "restart me",
    and restarting never fixes an unreachable database. Readiness owns that.
    """
    return {"status": "alive"}


@router.get("/metrics/runtime")
def runtime_metrics() -> Dict[str, Any]:
    """Per-process request counters and latency percentiles.

    Operational counterpart to /metrics/* (which serves ML model metrics).
    Authenticated like any other route — request volumes and error rates are
    operational detail, not public information.

    Keys are route TEMPLATES ("GET /digest/{symbol}"), so no user-supplied
    value appears here. See services/observability/metrics.py for the
    per-process / in-memory caveats.
    """
    from services.observability import snapshot

    return snapshot()
