"""
P1.3 — Webhook router.

POST /webhooks/zerodha/postback  — Kite Postback v2 receiver.

Security model:
  - No JWT required: this is a server-to-server call from Kite's infra,
    not a browser request. The JWT middleware skips /webhooks/* paths.
  - HMAC verification is delegated to postback_handler.verify_hmac().
  - We always return HTTP 200. Kite retries on non-2xx responses, which
    would cause duplicate inserts even with replay protection in place.
  - On HMAC failure the handler returns {"status": "rejected"} — still 200.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/zerodha/postback", response_model=None)
async def zerodha_postback(request: Request) -> JSONResponse:
    """
    Receive Kite Postback v2 order-update notifications.

    Always returns HTTP 200 to prevent Kite from retrying the same payload
    and triggering duplicate inserts. Legitimate skips (replay, non-terminal
    status, unknown user) are logged and returned as {"status": "skipped"}.
    """
    try:
        payload: dict[str, Any] = await request.json()
    except Exception:
        logger.warning("Postback: received non-JSON body — ignoring.")
        return JSONResponse({"status": "ignored", "reason": "parse_error"})

    try:
        from services.broker.zerodha.postback_handler import handle_postback
        result = handle_postback(payload)
    except Exception as exc:
        logger.error("Postback handler raised unexpectedly: %s", exc, exc_info=True)
        return JSONResponse({"status": "error", "reason": "internal"})

    return JSONResponse(result)
