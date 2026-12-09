"""
Zerodha OAuth helpers.

Builds the Kite Connect login URL and exchanges the one-time
request_token for a live access_token via the Kite SDK.

SECURITY RULES (§2.10):
  - request_token / access_token / public_token are NEVER logged.
  - They are returned as a TokenBundle; the caller (router) passes
    them directly to token_vault.py for envelope encryption.
  - No token ever reaches the LLM or appears in structured logs.
"""

from __future__ import annotations

import datetime
import logging
import os

from services.broker.types import TokenBundle

logger = logging.getLogger(__name__)

# IST = UTC+5:30; Kite tokens expire around 06:00 IST the next calendar day.
_IST_OFFSET = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
_TOKEN_EXPIRY_HOUR_IST = 6  # 06:00 IST


def _next_expiry_ist() -> datetime.datetime:
    """Return tomorrow 06:00 IST as a UTC-aware datetime."""
    now_ist = datetime.datetime.now(_IST_OFFSET)
    tomorrow_ist = (now_ist + datetime.timedelta(days=1)).replace(
        hour=_TOKEN_EXPIRY_HOUR_IST, minute=0, second=0, microsecond=0
    )
    return tomorrow_ist.astimezone(datetime.timezone.utc)


class ZerodhaOAuth:
    """Handles the Kite Connect v3 OAuth round-trip."""

    def __init__(self, api_key: str | None = None, api_secret: str | None = None) -> None:
        self._api_key = api_key or os.getenv("STOXY_KITE_API_KEY", "")
        self._api_secret = api_secret or os.getenv("STOXY_KITE_API_SECRET", "")
        if not self._api_key:
            logger.warning("STOXY_KITE_API_KEY is not set — OAuth URLs will be invalid.")

    # ------------------------------------------------------------------
    # URL builder
    # ------------------------------------------------------------------

    def get_login_url(self, state: str) -> str:
        """Return the Kite Connect login URL with a CSRF state parameter.

        Kite v3 login URL format (no state parameter in the SDK — we append it
        ourselves so the callback can verify CSRF protection):
            https://kite.zerodha.com/connect/login?api_key=<key>&v=3&state=<state>
        """
        return (
            f"https://kite.zerodha.com/connect/login"
            f"?api_key={self._api_key}&v=3&state={state}"
        )

    # ------------------------------------------------------------------
    # Token exchange
    # ------------------------------------------------------------------

    def exchange_token(self, request_token: str) -> TokenBundle:
        """Exchange a one-time request_token for live credentials.

        Uses the official kiteconnect SDK.  The checksum is:
            SHA256(api_key + request_token + api_secret)
        which the SDK computes internally inside generate_session().

        Returns a TokenBundle with the decrypted credentials.
        The caller MUST pass this to ZerodhaTokenVault before any DB write.
        """
        from kiteconnect import KiteConnect  # type: ignore[import]

        kite = KiteConnect(api_key=self._api_key)
        # generate_session raises KiteException on bad checksum / expired token
        session = kite.generate_session(
            request_token=request_token,
            api_secret=self._api_secret,
        )
        # Log only non-sensitive fields
        logger.info(
            "Kite session generated for user_id=%s login_time=%s",
            session.get("user_id"),
            session.get("login_time"),
        )
        return TokenBundle(
            access_token=session["access_token"],
            public_token=session.get("public_token"),
            broker_user_id=session["user_id"],
            expires_at=_next_expiry_ist(),
            login_time=session.get("login_time"),
        )
