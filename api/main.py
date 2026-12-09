# api/main.py

from dotenv import load_dotenv, find_dotenv
load_dotenv(find_dotenv(usecwd=True), override=False)

import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routers.predict import router as predict_router
from api.routers.top_picks import router as top_picks_router
from api.routers.dashboard import router as dashboard_router
from api.routers.metrics import router as metrics_router
from api.routers.feedback import router as feedback_router
from api.routers.alerts import router as alerts_router
from api.routers.digest import router as digest_router
from api.routers.earnings import router as earnings_router
from api.routers.strategies import router as strategies_router
from api.routers.watchlist import router as watchlist_router
from api.routers.scenarios import router as scenarios_router
from api.routers.risk import router as risk_router
from api.routers.targeted_predictions import router as targeted_router
from api.routers.sectors import router as sectors_router
from api.routers.signal_scores import router as signal_scores_router
from api.routers.broker import router as broker_router
from api.routers.portfolio import router as portfolio_router
from api.routers.webhooks import router as webhooks_router
from api.routers.mirror import router as mirror_router
from api.routers.chat import router as chat_router
from api.routers.coach import router as coach_router
from api.routers.journal import router as journal_router
from api.routers.guardian import router as guardian_router
from api.routers.brief import router as brief_router
from api.routers.events import router as events_router
from api.routers.rebalance import router as rebalance_router
from api.routers.mf import router as mf_router
from api.routers.drift import router as drift_router
from api.routers.family import router as family_router
from api.routers.suggestions import router as suggestions_router
from api.routers.health import router as health_router
from core.config import load_auth_config
from services.auth.middleware import SupabaseJWTMiddleware
from services.observability import RequestContextMiddleware
from services.observability.middleware import RequestIdLogFilter

def _configure_logging() -> None:
    """Attach a stdout handler and the request-id filter to the root logger.

    Uvicorn configures only its own loggers, so without this the application's
    records (access lines, warnings, the degraded-DB notice) are dropped on the
    floor — the app looked silent in production. Idempotent, and it never
    replaces handlers a host process has already installed.

    Also attaches the token-redaction filter, so no handler added here can emit
    a secret that core.logging_utils would have scrubbed.
    """
    import logging

    root = logging.getLogger()
    level = getattr(logging, os.getenv("STOXY_LOG_LEVEL", "INFO").upper(), logging.INFO)
    root.setLevel(level)

    if not any(getattr(h, "_stoxy_handler", False) for h in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s [%(name)s] rid=%(request_id)s %(message)s"
        ))
        handler._stoxy_handler = True  # type: ignore[attr-defined]
        # The filter supplies request_id, which the formatter above requires —
        # on the handler, since filters on a logger do not run for records
        # that merely propagate up to it.
        handler.addFilter(RequestIdLogFilter())
        root.addHandler(handler)

    try:
        from core.logging_utils import StoxyTokenRedactionFilter
        if not getattr(root, "_stoxy_redaction_filter_added", False):
            root.addFilter(StoxyTokenRedactionFilter())
            root._stoxy_redaction_filter_added = True  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover - redaction is best-effort here
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startup/shutdown hooks (replaces the deprecated @app.on_event)."""
    _configure_logging()
    # Resolved at call time, not import time: the handler is defined further down
    # alongside the routers it depends on.
    _warm_dividend_cache_on_startup()
    yield


app = FastAPI(
    title="Stoxy API",
    version="1.0.0",
    description="Stoxy — AI Decision Intelligence for Indian Stock Investors",
    lifespan=lifespan,
)

# ------------------------------------------------------
# Auth middleware (Supabase JWT verification)
# Must be added before CORS so CORS headers still reach pre-flight responses.
# The middleware skips /, /docs, /webhooks/* automatically.
# ------------------------------------------------------
_auth_cfg = load_auth_config()
app.add_middleware(SupabaseJWTMiddleware, jwt_secret=_auth_cfg["supabase_jwt_secret"])

# ------------------------------------------------------
# CORS — locked to dashboard origin (not wildcard)
# ------------------------------------------------------
_dashboard_origin = _auth_cfg["dashboard_origin"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=[_dashboard_origin, "http://localhost:3000", "http://localhost:3001", "http://localhost:3002", "http://localhost:3003"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------------------------------------------------
# Observability — registered last so it is the OUTERMOST middleware:
# requests rejected by auth still get a request id, access log and
# latency metric. Starlette applies middleware in reverse order.
# ------------------------------------------------------
app.add_middleware(RequestContextMiddleware)

# ------------------------------------------------------
# Routers
# ------------------------------------------------------
app.include_router(health_router)
app.include_router(predict_router)
app.include_router(suggestions_router)
app.include_router(top_picks_router)
app.include_router(dashboard_router)
app.include_router(metrics_router)
app.include_router(feedback_router)
app.include_router(alerts_router)
app.include_router(digest_router)
app.include_router(earnings_router)
app.include_router(strategies_router)
app.include_router(watchlist_router)
app.include_router(scenarios_router)
app.include_router(risk_router)
app.include_router(targeted_router)
app.include_router(sectors_router)
app.include_router(signal_scores_router)
app.include_router(broker_router)
app.include_router(portfolio_router)
app.include_router(webhooks_router)
app.include_router(mirror_router)
app.include_router(chat_router)
app.include_router(coach_router)
app.include_router(journal_router)
app.include_router(guardian_router)
app.include_router(brief_router)
app.include_router(events_router)
app.include_router(rebalance_router)
app.include_router(mf_router)
app.include_router(drift_router)
app.include_router(family_router)


def _warm_dividend_cache_on_startup() -> None:
    """Prefetch the dividend cache for symbols users actually hold/watch (falling
    back to the covered universe) so the first chat/digest of the day skips the
    cold yfinance latency. Non-blocking: warm_dividend_cache only submits to a
    background executor. Fully best-effort — never blocks or fails startup."""
    import logging
    _log = logging.getLogger("stoxy.api")
    try:
        from services.digest.symbol_digest import warm_dividend_cache

        symbols: set[str] = set()
        try:
            from storage.db import get_conn
            conn = get_conn()
            try:
                for tbl, col in (("user_holdings_snapshot", "symbol"), ("user_watchlist", "symbol")):
                    try:
                        rows = conn.execute(f"SELECT DISTINCT {col} FROM {tbl}").fetchall()
                        symbols.update(str(r[0]).upper() for r in rows if r and r[0])
                    except Exception:
                        continue  # table may not exist yet
            finally:
                conn.close()
        except Exception as exc:
            _log.debug("dividend warm: holdings/watchlist lookup failed: %s", exc)

        if not symbols:
            try:
                from core.config import load_stocks_config
                symbols.update(s.upper() for s in load_stocks_config().get("underlyings", []))
            except Exception as exc:
                _log.debug("dividend warm: universe fallback failed: %s", exc)

        if symbols:
            warm_dividend_cache(sorted(symbols))
    except Exception as exc:  # noqa: BLE001
        _log.warning("dividend cache warm-up skipped: %s", exc)


@app.get("/")
def root():
    return {
        "status": "running",
        "service": "Stoxy API",
        "version": "1.0.0"
    }
