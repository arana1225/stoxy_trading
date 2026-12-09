"""Groww access-token generator — TOTP mode.

Groww's Trade API does not use a browser OAuth redirect. Instead the caller
generates a daily access token server-side:

    POST https://api.groww.in/v1/token/api/access
      headers: Authorization: Bearer <API_KEY>, Content-Type: application/json
      body:    {"key_type": "totp", "totp": "<current 6-digit TOTP>"}
      resp:    {"token": "...", "sessionName": "...", "expiry": "YYYY-MM-DDTHH:MM:SS", ...}

The access token expires daily (~06:00 IST). Because we hold the API key +
TOTP seed we can regenerate it without any user interaction (see
GrowwTokenVault.load_or_refresh) — this is why Groww needs no daily reconnect.

TOTP is computed with the standard library (RFC 6238, SHA1, 30s step, 6 digits)
so we add no third-party dependency and stay hermetic in tests.

SECURITY:
  - The API key and TOTP seed are NEVER logged.
  - The generated access token is returned in a TokenBundle for the vault to
    encrypt; it never reaches the LLM or structured logs.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import logging
import struct
import time

from services.broker.types import TokenBundle

logger = logging.getLogger(__name__)

_TOKEN_URL = "https://api.groww.in/v1/token/api/access"
_IST_OFFSET = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
_TOKEN_EXPIRY_HOUR_IST = 6  # Groww access tokens expire ~06:00 IST next day.


# ---------------------------------------------------------------------------
# RFC 6238 TOTP (stdlib only)
# ---------------------------------------------------------------------------

def _pad_b32(s: str) -> str:
    return s + "=" * ((8 - len(s) % 8) % 8)


def _totp_now(
    seed_b32: str,
    for_time: float | None = None,
    step: int = 30,
    digits: int = 6,
) -> str:
    """Return the current TOTP code for a base32 seed (RFC 6238, SHA1)."""
    normalized = seed_b32.strip().replace(" ", "").upper()
    key = base64.b32decode(_pad_b32(normalized))
    counter = int((for_time if for_time is not None else time.time()) // step)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(binary % (10 ** digits)).zfill(digits)


def _next_expiry_ist() -> datetime.datetime:
    """Fallback expiry: next 06:00 IST, returned as tz-aware UTC."""
    now_ist = datetime.datetime.now(_IST_OFFSET)
    tomorrow_ist = (now_ist + datetime.timedelta(days=1)).replace(
        hour=_TOKEN_EXPIRY_HOUR_IST, minute=0, second=0, microsecond=0
    )
    return tomorrow_ist.astimezone(datetime.timezone.utc)


def _parse_expiry(raw: str | None) -> datetime.datetime:
    """Parse Groww's naive 'YYYY-MM-DDTHH:MM:SS' expiry (assumed IST) → UTC.

    Falls back to the next 06:00 IST when absent or unparseable.
    """
    if not raw:
        return _next_expiry_ist()
    try:
        parsed = datetime.datetime.fromisoformat(raw)
    except ValueError:
        return _next_expiry_ist()
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_IST_OFFSET)
    return parsed.astimezone(datetime.timezone.utc)


class GrowwTokenGenerator:
    """Generates a Groww daily access token from an API key + TOTP seed."""

    def generate_totp(self, api_key: str, totp_seed: str) -> TokenBundle:
        """Exchange (api_key, totp_seed) for a daily access token."""
        import requests

        code = _totp_now(totp_seed)
        resp = requests.post(
            _TOKEN_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-API-VERSION": "1.0",
            },
            json={"key_type": "totp", "totp": code},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()

        token = data.get("token", "")
        session_name = data.get("sessionName") or "groww-user"
        logger.info("Groww access token generated for session=%s", session_name)

        return TokenBundle(
            access_token=token,
            public_token=None,
            broker_user_id=session_name,
            expires_at=_parse_expiry(data.get("expiry")),
        )
