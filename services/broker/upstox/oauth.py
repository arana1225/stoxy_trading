"""
Upstox OAuth helpers — P3.6

Builds the Upstox v2 authorization URL and exchanges the one-time
auth_code for long-lived credentials.

SECURITY RULES:
  - auth_code / access_token are NEVER logged.
  - Returned as a TokenBundle; caller passes to token_vault for encryption.
  - No token reaches the LLM or structured logs.
"""

from __future__ import annotations

import datetime
import logging
import os

from services.broker.types import TokenBundle

logger = logging.getLogger(__name__)

_IST_OFFSET = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

# Upstox access tokens expire at 06:00 IST the next day (similar to Kite).
_TOKEN_EXPIRY_HOUR_IST = 6

_AUTH_BASE = "https://api.upstox.com/v2/login/authorization/dialog"
_TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"


def _next_expiry_ist() -> datetime.datetime:
    now_ist = datetime.datetime.now(_IST_OFFSET)
    tomorrow_ist = (now_ist + datetime.timedelta(days=1)).replace(
        hour=_TOKEN_EXPIRY_HOUR_IST, minute=0, second=0, microsecond=0
    )
    return tomorrow_ist.astimezone(datetime.timezone.utc)


class UpstoxOAuth:
    """Handles the Upstox v2 OAuth round-trip."""

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        redirect_uri: str | None = None,
    ) -> None:
        self._client_id = client_id or os.getenv("UPSTOX_CLIENT_ID", "")
        self._client_secret = client_secret or os.getenv("UPSTOX_CLIENT_SECRET", "")
        self._redirect_uri = redirect_uri or os.getenv("UPSTOX_REDIRECT_URI", "")
        if not self._client_id:
            logger.warning("UPSTOX_CLIENT_ID is not set — OAuth URLs will be invalid.")

    def get_login_url(self, state: str) -> str:
        """Return the Upstox v2 authorization URL."""
        from urllib.parse import urlencode
        params = urlencode({
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "state": state,
        })
        return f"{_AUTH_BASE}?{params}"

    def exchange_token(self, auth_code: str) -> TokenBundle:
        """Exchange auth_code for long-lived credentials via Upstox token endpoint."""
        import requests

        payload = {
            "code": auth_code,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "redirect_uri": self._redirect_uri,
            "grant_type": "authorization_code",
        }
        resp = requests.post(_TOKEN_URL, data=payload, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        user_id = data.get("user_id") or data.get("upstox_user_id", "")
        logger.info("Upstox session generated for user_id=%s", user_id)

        return TokenBundle(
            access_token=data["access_token"],
            public_token=None,
            broker_user_id=user_id,
            expires_at=_next_expiry_ist(),
        )
