"""Fake Kite Connect server (FastAPI) — D-2.

Stage 3.2-A foundation. Provides a minimal FastAPI app that mimics the
real Kite Connect surface enough for the broker test suite to exercise:

- OAuth login redirect           ``GET /connect/oauth/login``
- Session-token exchange         ``POST /session/token``
- Holdings + positions           ``GET /portfolio/{holdings,positions}``
- User profile                   ``GET /user/profile``
- Postback signature simulator   ``POST /webhooks/postback``

Holdings payload uses three of the D-4 fixture symbols (RELIANCE / TCS
/ HDFCBANK) with response shapes identical to the real Kite Connect
documented responses (cf. ``services/broker/zerodha/client.py``
``get_holdings`` / ``get_positions`` parsers).

The HMAC postback contract mirrors the real Kite scheme verified by
``services/broker/zerodha/postback_handler.py``::

    checksum = sha256(order_id + order_timestamp + api_secret)

Operating constraints
---------------------
- No real credentials accepted. The fake honours only the test API
  key/secret declared in :data:`TEST_KITE_API_KEY` /
  :data:`TEST_KITE_API_SECRET`.
- No socket bind. Tests pin httpx ASGI transport at the app via
  :func:`make_kite_client_pointing_at` — no port, no network.
- All payloads deterministic; no live calls.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from typing import Any, Dict, List, Optional

import httpx
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

# ---------------------------------------------------------------------------
# Test-only credentials. Never the production values.
# ---------------------------------------------------------------------------

TEST_KITE_API_KEY = "test_kite_key"
TEST_KITE_API_SECRET = "test_kite_secret"

TEST_ACCESS_TOKEN = "test-access-token-abcdef0123456789"
TEST_PUBLIC_TOKEN = "test-public-token-fedcba9876543210"
TEST_KITE_USER_ID = "ZQ0001"

# Default test holdings — three of the D-4 symbols.
_TEST_HOLDINGS: List[Dict[str, Any]] = [
    {
        "tradingsymbol": "RELIANCE",
        "exchange": "NSE",
        "isin": "INE002A01018",
        "quantity": 10.0,
        "t1_quantity": 0,
        "average_price": 2400.0,
        "last_price": 2900.0,
        "pnl": 5000.0,
        "day_change": 20.0,
        "day_change_percentage": 0.7,
        "product": "CNC",
    },
    {
        "tradingsymbol": "TCS",
        "exchange": "NSE",
        "isin": "INE467B01029",
        "quantity": 5.0,
        "t1_quantity": 0,
        "average_price": 3200.0,
        "last_price": 3500.0,
        "pnl": 1500.0,
        "day_change": -10.0,
        "day_change_percentage": -0.3,
        "product": "CNC",
    },
    {
        "tradingsymbol": "HDFCBANK",
        "exchange": "NSE",
        "isin": "INE040A01034",
        "quantity": 12.0,
        "t1_quantity": 0,
        "average_price": 1500.0,
        "last_price": 1620.0,
        "pnl": 1440.0,
        "day_change": 5.0,
        "day_change_percentage": 0.3,
        "product": "CNC",
    },
]

# Default test positions — empty net/day for happy-path tests.
_TEST_POSITIONS: Dict[str, List[Dict[str, Any]]] = {"net": [], "day": []}

_TEST_PROFILE: Dict[str, Any] = {
    "user_id": TEST_KITE_USER_ID,
    "user_name": "Stoxy QA Test User",
    "user_shortname": "qa-user",
    "email": "qa-user@stoxy.test",
    "user_type": "individual",
    "broker": "ZERODHA",
    "exchanges": ["NSE", "BSE", "MCX"],
    "products": ["CNC", "MIS", "NRML"],
    "order_types": ["MARKET", "LIMIT", "SL", "SL-M"],
}


# ---------------------------------------------------------------------------
# Postback HMAC helper (mirrors postback_handler.verify_hmac contract)
# ---------------------------------------------------------------------------

def make_postback_checksum(order_id: str, timestamp: str, api_secret: str = TEST_KITE_API_SECRET) -> str:
    """Return the sha256 checksum Kite would emit for a postback body."""
    return hashlib.sha256((order_id + timestamp + api_secret).encode()).hexdigest()


# ---------------------------------------------------------------------------
# Factory + httpx helpers
# ---------------------------------------------------------------------------


def make_fake_kite_app(
    *,
    holdings: Optional[List[Dict[str, Any]]] = None,
    positions: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    profile: Optional[Dict[str, Any]] = None,
    api_secret: str = TEST_KITE_API_SECRET,
    callback_redirect_to: str = "http://stoxy.test/broker/zerodha/callback",
) -> FastAPI:
    """Build a fresh FastAPI app mimicking the Kite Connect API.

    Each call returns an independent FastAPI instance so tests can
    parametrise the holdings / positions / profile payload without
    leaking state across cases.
    """
    state_holdings = list(holdings) if holdings is not None else list(_TEST_HOLDINGS)
    state_positions = (
        {"net": list(positions.get("net", [])), "day": list(positions.get("day", []))}
        if positions is not None
        else {"net": [], "day": []}
    )
    state_profile = dict(profile) if profile is not None else dict(_TEST_PROFILE)

    app = FastAPI(
        title="Stoxy QA Fake Kite Connect",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    # -- OAuth login URL — Kite redirects the user back to our callback
    @app.get("/connect/oauth/login")
    async def oauth_login(api_key: Optional[str] = None, redirect_params: Optional[str] = None):
        if api_key not in (None, TEST_KITE_API_KEY):
            # Real Kite does not 400 here; it just redirects with an error.
            return RedirectResponse(
                url=f"{callback_redirect_to}?status=error&error_type=TokenException",
                status_code=302,
            )
        request_token = f"req-{uuid.uuid4().hex[:16]}"
        target = f"{callback_redirect_to}?request_token={request_token}&action=login&status=success"
        if redirect_params:
            target += f"&{redirect_params}"
        return RedirectResponse(url=target, status_code=302)

    # -- Session token exchange
    @app.post("/session/token")
    async def session_token(
        api_key: str = Form(...),
        request_token: str = Form(...),
        checksum: str = Form(...),
    ) -> JSONResponse:
        if api_key != TEST_KITE_API_KEY:
            return JSONResponse(
                status_code=403,
                content={"status": "error", "error_type": "TokenException", "message": "invalid api_key"},
            )
        expected = hashlib.sha256((api_key + request_token + api_secret).encode()).hexdigest()
        if checksum != expected:
            return JSONResponse(
                status_code=403,
                content={"status": "error", "error_type": "TokenException", "message": "checksum mismatch"},
            )
        return JSONResponse(
            status_code=200,
            content={
                "status": "success",
                "data": {
                    "user_id": TEST_KITE_USER_ID,
                    "user_name": state_profile["user_name"],
                    "user_shortname": state_profile["user_shortname"],
                    "email": state_profile["email"],
                    "broker": "ZERODHA",
                    "access_token": TEST_ACCESS_TOKEN,
                    "public_token": TEST_PUBLIC_TOKEN,
                    "refresh_token": "",
                    "login_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "api_key": api_key,
                },
            },
        )

    # -- Portfolio
    @app.get("/portfolio/holdings")
    async def get_holdings() -> JSONResponse:
        return JSONResponse({"status": "success", "data": state_holdings})

    @app.get("/portfolio/positions")
    async def get_positions() -> JSONResponse:
        return JSONResponse({"status": "success", "data": state_positions})

    # -- User profile
    @app.get("/user/profile")
    async def get_profile() -> JSONResponse:
        return JSONResponse({"status": "success", "data": state_profile})

    # -- Postback simulator: verifies the same HMAC the real handler expects.
    @app.post("/webhooks/postback")
    async def postback(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="invalid_json")
        order_id = str(payload.get("order_id", ""))
        timestamp = str(payload.get("order_timestamp", ""))
        checksum = str(payload.get("checksum", ""))
        if not order_id or not timestamp or not checksum:
            return JSONResponse(
                status_code=400,
                content={"status": "rejected", "reason": "missing_fields"},
            )
        expected = make_postback_checksum(order_id, timestamp, api_secret)
        if checksum != expected:
            return JSONResponse(
                status_code=400,
                content={"status": "rejected", "reason": "hmac_failed"},
            )
        return JSONResponse({"status": "accepted", "order_id": order_id})

    # Stash test config on the app object for fixtures that need it.
    app.state.api_key = TEST_KITE_API_KEY
    app.state.api_secret = api_secret
    app.state.access_token = TEST_ACCESS_TOKEN
    app.state.public_token = TEST_PUBLIC_TOKEN
    app.state.kite_user_id = TEST_KITE_USER_ID
    app.state.callback_redirect_to = callback_redirect_to

    return app


def make_kite_client_pointing_at(app: FastAPI, *, base_url: str = "http://fake-kite.test") -> httpx.AsyncClient:
    """Return an httpx.AsyncClient bound to the fake Kite app via ASGI transport.

    Caller is responsible for closing the client (``await client.aclose()`` or
    ``async with``).
    """
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url=base_url)


__all__ = [
    "TEST_KITE_API_KEY",
    "TEST_KITE_API_SECRET",
    "TEST_ACCESS_TOKEN",
    "TEST_PUBLIC_TOKEN",
    "TEST_KITE_USER_ID",
    "make_fake_kite_app",
    "make_kite_client_pointing_at",
    "make_postback_checksum",
]
