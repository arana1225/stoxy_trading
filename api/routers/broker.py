"""
Broker API router — Zerodha OAuth flow + account management.

Endpoints (§2.7):
  POST   /broker/{broker}/connect        → {oauth_url, state}
  GET    /broker/{broker}/callback       → 302 redirect to UI
  POST   /broker/{broker}/reauth         → {oauth_url, state}
  DELETE /broker/{broker}/disconnect     → {deleted: true}
  GET    /broker/accounts                → [{broker, broker_user_id, status, …}]

JWT is required for all except /webhooks/* (handled in its own router).
user_id comes from request.state.user.id — never from the path.

SECURITY (§2.10):
  - request_token / access_token never appear in response bodies or logs.
  - CSRF state is stored in Redis (TTL 10 min); validated on callback.
  - Postback HMAC verification is NOT here — see api/routers/webhooks.py (Wave 2).
"""

from __future__ import annotations

import datetime
import logging
import os
import secrets
import sqlite3
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/broker", tags=["broker"])

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"

_SUPPORTED_BROKERS = {"zerodha", "upstox", "groww"}

# Dashboard UI origin for post-OAuth redirect
_DASHBOARD_ORIGIN = os.getenv("DASHBOARD_ORIGIN", "http://localhost:3000")


# ---------------------------------------------------------------------------
# Redis state store (10-min TTL for CSRF state)
# ---------------------------------------------------------------------------

def _redis_client():
    """Return a Redis client, or None if Redis is unavailable (dev fallback)."""
    redis_url = os.getenv("REDIS_URL", "")
    if not redis_url:
        return None
    try:
        import redis  # type: ignore[import]
        return redis.from_url(redis_url, decode_responses=True)
    except Exception as exc:
        logger.warning("Redis unavailable (%s) — using in-process CSRF store (dev only).", exc)
        return None


# In-process fallback for dev (single-worker only)
_DEV_STATE_STORE: dict[str, str] = {}


def _store_csrf_state(state: str, user_id: str) -> None:
    r = _redis_client()
    if r:
        try:
            r.setex(f"oauth:state:{state}", 600, user_id)
            return
        except Exception as exc:
            logger.warning("Redis setex failed (%s) — falling back to in-process store.", exc)
    _DEV_STATE_STORE[state] = user_id


def _pop_csrf_state(state: str) -> str | None:
    r = _redis_client()
    if r:
        try:
            key = f"oauth:state:{state}"
            user_id = r.get(key)
            if user_id:
                r.delete(key)
            return user_id
        except Exception as exc:
            logger.warning("Redis get failed (%s) — falling back to in-process store.", exc)
    return _DEV_STATE_STORE.pop(state, None)


# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------

def _db_conn() -> sqlite3.Connection:
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3  # type: ignore[import]
            conn = sqlcipher3.connect(str(_DB_PATH))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(_DB_PATH))
    except ImportError:
        conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


def _get_account_row(user_id: str, broker: str) -> dict | None:
    conn = _db_conn()
    try:
        row = conn.execute(
            "SELECT * FROM user_broker_accounts WHERE user_id=? AND broker=?",
            (user_id, broker),
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------

class ConnectResponse(BaseModel):
    oauth_url: str
    state: str


class AccountSummary(BaseModel):
    broker: str
    broker_user_id: str
    status: str
    token_expires_at: str
    last_synced_at: str | None


class DisconnectResponse(BaseModel):
    deleted: bool


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/{broker}/connect", response_model=ConnectResponse)
def connect_broker(
    broker: str,
    user: UserClaims = Depends(get_current_user),
    response: Response = None,
) -> ConnectResponse:
    """Initiate OAuth. Returns the login URL + CSRF state token."""
    _assert_supported(broker)
    _assert_redirect_broker(broker)
    state = secrets.token_urlsafe(32)
    _store_csrf_state(state, user.id)

    # Kite Connect (and some other brokers) don't echo the state param back in
    # the callback — store user_id in a short-lived cookie on the API domain so
    # the callback can identify the user without relying on state echo.
    if response is not None:
        response.set_cookie(
            key="_kite_uid",
            value=user.id,
            max_age=600,
            httponly=True,
            samesite="lax",
        )

    from services.broker import get_broker_client
    client = get_broker_client(broker)  # no token needed just for URL
    oauth_url = client.get_oauth_url(state)
    return ConnectResponse(oauth_url=oauth_url, state=state)


@router.get("/{broker}/callback")
def oauth_callback(
    broker: str,
    request: Request,
    background_tasks: BackgroundTasks,
) -> RedirectResponse:
    """Kite redirects here after the user logs in.

    Validates CSRF state (or cookie fallback), exchanges request_token,
    stores encrypted token, then redirects the browser to /connect.

    Note: Kite Connect v3 does not echo the state param in the callback.
    We fall back to a short-lived HttpOnly cookie set during /connect.
    """
    _assert_supported(broker)

    request_token = request.query_params.get("request_token", "")
    state = request.query_params.get("state", "")
    status_param = request.query_params.get("status", "")

    # Kite may redirect with status=failed if the user cancelled
    if status_param == "failed" or not request_token:
        resp = RedirectResponse(url=f"{_DASHBOARD_ORIGIN}/connect?status=cancelled")
        resp.delete_cookie("_kite_uid")
        return resp

    # Try state-based CSRF check first (standard OAuth providers)
    user_id = _pop_csrf_state(state) if state else None

    # Kite Connect doesn't echo state — fall back to cookie set during /connect
    if not user_id:
        user_id = request.cookies.get("_kite_uid")

    if not user_id:
        logger.warning("OAuth callback: no valid state or cookie for broker=%s state=%s", broker, state)
        resp = RedirectResponse(url=f"{_DASHBOARD_ORIGIN}/connect?status=error&reason=invalid_state")
        resp.delete_cookie("_kite_uid")
        return resp

    try:
        from services.broker import get_broker_client

        client = get_broker_client(broker)
        # Upstox uses 'code' param; Zerodha uses 'request_token'
        auth_code = request_token or request.query_params.get("code", "")
        bundle = client.exchange_token(auth_code)

        if broker == "zerodha":
            from services.broker.zerodha.token_vault import ZerodhaTokenVault
            ZerodhaTokenVault().store(user_id=user_id, bundle=bundle)
        elif broker == "upstox":
            from services.broker.upstox.token_vault import UpstoxTokenVault
            UpstoxTokenVault().store(user_id=user_id, bundle=bundle)

    except Exception as exc:
        exc_lower = str(exc).lower()
        if "expired" in exc_lower or "connect session" in exc_lower or "invalid" in exc_lower:
            reason = "session_expired"
        elif "api_key" in exc_lower:
            reason = "invalid_api_key"
        else:
            reason = "token_exchange"
        logger.error("OAuth token exchange failed broker=%s reason=%s: %s", broker, reason, exc)
        resp = RedirectResponse(
            url=f"{_DASHBOARD_ORIGIN}/connect?status=error&reason={reason}&broker={broker}"
        )
        resp.delete_cookie("_kite_uid")
        return resp

    # Fire-and-forget: sync holdings + today's trades in the background.
    # The browser gets the redirect immediately; sync completes asynchronously.
    background_tasks.add_task(_bg_sync_after_connect, user_id, broker)

    resp = RedirectResponse(url=f"{_DASHBOARD_ORIGIN}/connect?status=ok&broker={broker}")
    resp.delete_cookie("_kite_uid")
    return resp


def _bg_sync_after_connect(user_id: str, broker: str) -> None:
    """Background task: sync holdings + today's trades after a successful OAuth connect."""
    try:
        from services.portfolio.sync import sync_all
        result = sync_all(user_id)
        logger.info("Post-connect sync user_id=%s broker=%s result=%s", user_id, broker, result)
    except Exception as exc:
        logger.error("Post-connect sync failed user_id=%s broker=%s: %s", user_id, broker, exc)


@router.post("/{broker}/reauth", response_model=ConnectResponse)
def reauth_broker(
    broker: str,
    user: UserClaims = Depends(get_current_user),
    response: Response = None,
) -> ConnectResponse:
    """Re-initiate OAuth for an expired token.  Same flow as /connect."""
    _assert_supported(broker)
    _assert_redirect_broker(broker)
    state = secrets.token_urlsafe(32)
    _store_csrf_state(state, user.id)

    if response is not None:
        response.set_cookie(
            key="_kite_uid",
            value=user.id,
            max_age=600,
            httponly=True,
            samesite="lax",
        )

    from services.broker import get_broker_client
    client = get_broker_client(broker)
    oauth_url = client.get_oauth_url(state)
    return ConnectResponse(oauth_url=oauth_url, state=state)


# ---------------------------------------------------------------------------
# Groww credential connect (not a redirect broker)
# ---------------------------------------------------------------------------

class GrowwConnectRequest(BaseModel):
    api_key: str
    totp_seed: str


class GrowwConnectResponse(BaseModel):
    connected: bool
    broker_user_id: str


@router.post("/groww/connect-credentials", response_model=GrowwConnectResponse)
def connect_groww_credentials(
    body: GrowwConnectRequest,
    user: UserClaims = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
) -> GrowwConnectResponse:
    """Connect Groww via API key + TOTP seed (Groww is not a redirect broker).

    Generates the daily access token server-side and stores it — plus the API
    key + TOTP seed, encrypted — so the token auto-refreshes each day with no
    reconnect. Secrets are never logged or echoed back.
    """
    api_key = (body.api_key or "").strip()
    totp_seed = (body.totp_seed or "").strip()
    if not api_key or not totp_seed:
        raise HTTPException(
            status_code=400,
            detail={"code": "missing_credentials", "message": "Both API key and TOTP seed are required."},
        )

    from services.broker.groww.oauth import GrowwTokenGenerator
    from services.broker.groww.token_vault import GrowwTokenVault

    try:
        bundle = GrowwTokenGenerator().generate_totp(api_key, totp_seed)
    except Exception as exc:
        # Log the exception TYPE only — never the message, which could echo a secret.
        logger.error("Groww connect failed for user_id=%s: %s", user.id, type(exc).__name__)
        raise HTTPException(
            status_code=400,
            detail={
                "code": "groww_auth_failed",
                "message": "Could not connect to Groww. Double-check your API key and TOTP seed, then try again.",
            },
        )

    GrowwTokenVault().store(user.id, bundle, api_key=api_key, totp_seed=totp_seed)

    if background_tasks is not None:
        background_tasks.add_task(_bg_sync_after_connect, user.id, "groww")

    return GrowwConnectResponse(connected=True, broker_user_id=bundle.broker_user_id)


@router.delete("/{broker}/disconnect", response_model=DisconnectResponse)
def disconnect_broker(
    broker: str,
    user: UserClaims = Depends(get_current_user),
) -> DisconnectResponse:
    """Hard-delete tokens and account row (DPDP compliance)."""
    _assert_supported(broker)
    if broker == "zerodha":
        from services.broker.zerodha.token_vault import ZerodhaTokenVault
        ZerodhaTokenVault().revoke(user_id=user.id)
    elif broker == "upstox":
        from services.broker.upstox.token_vault import UpstoxTokenVault
        UpstoxTokenVault().revoke(user_id=user.id)
    elif broker == "groww":
        from services.broker.groww.token_vault import GrowwTokenVault
        GrowwTokenVault().revoke(user_id=user.id)
    return DisconnectResponse(deleted=True)


@router.get("/accounts", response_model=list[AccountSummary])
def list_accounts(
    user: UserClaims = Depends(get_current_user),
) -> list[AccountSummary]:
    """Return all connected broker accounts for the current user."""
    conn = _db_conn()
    try:
        rows = conn.execute(
            """
            SELECT broker, broker_user_id, status, token_expires_at, last_synced_at
            FROM user_broker_accounts
            WHERE user_id = ? AND status != 'revoked'
            ORDER BY connected_at DESC
            """,
            (user.id,),
        ).fetchall()
    finally:
        conn.close()

    return [
        AccountSummary(
            broker=r["broker"],
            broker_user_id=r["broker_user_id"],
            status=r["status"],
            token_expires_at=r["token_expires_at"],
            last_synced_at=r["last_synced_at"],
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Manual sync endpoint
# ---------------------------------------------------------------------------

class SyncResponse(BaseModel):
    syncing: bool
    message: str


class SyncStatusResponse(BaseModel):
    holdings_count: int
    last_synced_at: str | None
    trade_rows_today: int


@router.post("/{broker}/sync", response_model=SyncResponse)
def trigger_sync(
    broker: str,
    user: UserClaims = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
) -> SyncResponse:
    """Manually trigger a holdings + today's-trades sync in the background."""
    _assert_supported(broker)
    if background_tasks is not None:
        background_tasks.add_task(_bg_sync_after_connect, user.id, broker)
    return SyncResponse(syncing=True, message="Portfolio sync started")


@router.get("/{broker}/sync-status", response_model=SyncStatusResponse)
def get_sync_status(
    broker: str,
    user: UserClaims = Depends(get_current_user),
) -> SyncStatusResponse:
    """Return current sync state: holdings count, last_synced_at, today's trade count."""
    _assert_supported(broker)
    conn = _db_conn()
    try:
        acc = conn.execute(
            "SELECT last_synced_at FROM user_broker_accounts "
            "WHERE user_id=? AND broker=? AND status='active'",
            (user.id, broker),
        ).fetchone()

        holdings_count = conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM user_holdings_snapshot
            WHERE user_id = ?
              AND snapshot_at = (
                  SELECT MAX(snapshot_at) FROM user_holdings_snapshot WHERE user_id = ?
              )
            """,
            (user.id, user.id),
        ).fetchone()

        today_start = datetime.datetime.utcnow().date().isoformat()
        trade_rows = conn.execute(
            "SELECT COUNT(*) AS cnt FROM user_trade_history "
            "WHERE user_id=? AND source='api_accumulation' AND trade_ts >= ?",
            (user.id, today_start),
        ).fetchone()
    finally:
        conn.close()

    return SyncStatusResponse(
        holdings_count=holdings_count["cnt"] if holdings_count else 0,
        last_synced_at=acc["last_synced_at"] if acc else None,
        trade_rows_today=trade_rows["cnt"] if trade_rows else 0,
    )


# ---------------------------------------------------------------------------
# Guard
# ---------------------------------------------------------------------------

def _assert_supported(broker: str) -> None:
    if broker not in _SUPPORTED_BROKERS:
        raise HTTPException(
            status_code=400,
            detail={"code": "unsupported_broker", "message": f"Broker {broker!r} is not supported."},
        )


# Brokers that connect via a browser OAuth redirect (Zerodha, Upstox). Groww is
# credential-based and must use POST /broker/groww/connect-credentials instead.
_REDIRECT_BROKERS = {"zerodha", "upstox"}


def _assert_redirect_broker(broker: str) -> None:
    if broker not in _REDIRECT_BROKERS:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "use_credentials",
                "message": f"{broker!r} does not use a login redirect — connect with an API key instead.",
            },
        )
