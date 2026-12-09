"""Groww broker adapter — REST client (P-broker-3).

Implements BaseBrokerClient against the Groww Trade API (base
https://api.groww.in/v1). Groww is credential-based, not redirect-OAuth, so
get_oauth_url / exchange_token are not supported — connection happens via the
credential-connect endpoint (see api/routers/broker.py) using GrowwTokenGenerator.

Capability flags:
  has_history_api    = False  (Groww console-export mapping not yet wired)
  supports_postback  = False
  supports_websocket = False
  token_lifetime     = 24h    (daily 06:00 IST; auto-refreshed by the vault)

Verified endpoints:
  GET /holdings/user   → long-term DEMAT holdings (cost basis; no LTP/PnL)
  GET /positions/user  → open positions

Endpoints not yet mapped (order book, trade book, funds, GTT) degrade to empty
results rather than calling an unverified contract — holdings/portfolio sync
still works. These are honest stubs, not fabricated responses.

SECURITY: access_token is injected at construction from the vault and never
logged.
"""

from __future__ import annotations

import datetime
import logging
import threading
import time
from typing import IO, Optional

from services.broker.base import BaseBrokerClient
from services.broker.types import (
    GTT,
    Holding,
    Margins,
    Order,
    Position,
    TokenBundle,
    Trade,
)

logger = logging.getLogger(__name__)

_GROWW_API_BASE = "https://api.groww.in/v1"
_API_VERSION = "1.0"


# ---------------------------------------------------------------------------
# Conservative rate limiter (shared across instances)
# ---------------------------------------------------------------------------

class _TokenBucket:
    def __init__(self, rate: float = 8.0, capacity: float = 8.0) -> None:
        self._rate = rate
        self._capacity = capacity
        self._tokens = capacity
        self._last = time.monotonic()
        self._lock = threading.Lock()

    def acquire(self, timeout: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                now = time.monotonic()
                self._tokens = min(self._capacity, self._tokens + (now - self._last) * self._rate)
                self._last = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return True
            wait = 1.0 / self._rate
            if time.monotonic() + wait > deadline:
                return False
            time.sleep(wait)


_RATE_LIMITER = _TokenBucket(rate=8.0, capacity=8.0)


def _f(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class GrowwClient(BaseBrokerClient):
    """Groww Trade API adapter backed by direct REST calls."""

    has_history_api: bool = False
    supports_postback: bool = False
    supports_websocket: bool = False
    token_lifetime: datetime.timedelta = datetime.timedelta(hours=24)

    def __init__(self, token_bundle: Optional[TokenBundle] = None) -> None:
        self._bundle = token_bundle

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------

    def _headers(self) -> dict:
        if self._bundle is None:
            raise RuntimeError("GrowwClient has no token — call get_broker_client('groww', bundle).")
        return {
            "Authorization": f"Bearer {self._bundle.access_token}",
            "Accept": "application/json",
            "X-API-VERSION": _API_VERSION,
        }

    def _get(self, path: str, params: dict | None = None) -> dict:
        import requests

        if not _RATE_LIMITER.acquire(timeout=30.0):
            raise RuntimeError("Groww rate-limiter timeout.")
        resp = requests.get(f"{_GROWW_API_BASE}{path}", headers=self._headers(), params=params or {}, timeout=15)
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _rows(data: dict | list, key: str) -> list[dict]:
        """Extract a list of row dicts, tolerating Groww's response envelope.

        Handles {"payload": {key: [...]}}, {"payload": [...]}, {key: [...]}, [...].
        """
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        payload = data.get("payload")
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)]
        if isinstance(payload, dict) and isinstance(payload.get(key), list):
            return [x for x in payload[key] if isinstance(x, dict)]
        if isinstance(data.get(key), list):
            return [x for x in data[key] if isinstance(x, dict)]
        return []

    # ------------------------------------------------------------------
    # OAuth / token lifecycle — Groww is credential-based, not redirect
    # ------------------------------------------------------------------

    def get_oauth_url(self, state: str) -> str:
        raise NotImplementedError(
            "Groww does not use a browser OAuth redirect. Connect with an API key + "
            "TOTP seed via POST /broker/groww/connect-credentials."
        )

    def exchange_token(self, request_token: str) -> TokenBundle:
        raise NotImplementedError(
            "Groww has no request_token exchange. Use GrowwTokenGenerator.generate_totp()."
        )

    def refresh_token(self, account: dict) -> TokenBundle:
        """Regenerate the daily token when the plaintext refresh material is supplied.

        The normal auto-refresh path is GrowwTokenVault.load_or_refresh(); this
        satisfies the interface for callers holding the material directly.
        """
        api_key = account.get("api_key")
        totp_seed = account.get("totp_seed")
        if not api_key or not totp_seed:
            raise NotImplementedError("refresh_token requires api_key + totp_seed; use the vault path.")
        from services.broker.groww.oauth import GrowwTokenGenerator

        return GrowwTokenGenerator().generate_totp(api_key, totp_seed)

    # ------------------------------------------------------------------
    # Portfolio data (verified endpoints)
    # ------------------------------------------------------------------

    def get_holdings(self) -> list[Holding]:
        data = self._get("/holdings/user")
        holdings: list[Holding] = []
        for item in self._rows(data, "holdings"):
            symbol = item.get("trading_symbol", "")
            # Groww holdings return cost basis only — no LTP/PnL in this payload.
            holdings.append(Holding(
                symbol=symbol,
                exchange=item.get("exchange", "NSE"),
                isin=item.get("isin"),
                quantity=_f(item.get("quantity")),
                avg_price=_f(item.get("average_price")),
                last_price=0.0,
                pnl=0.0,
                day_change=0.0,
                tradingsymbol=symbol,
            ))
        return holdings

    def get_positions(self) -> list[Position]:
        data = self._get("/positions/user")
        positions: list[Position] = []
        for item in self._rows(data, "positions"):
            positions.append(Position(
                symbol=item.get("trading_symbol", ""),
                exchange=item.get("exchange", "NSE"),
                product=item.get("product", "CNC"),
                quantity=int(_f(item.get("quantity"))),
                overnight_quantity=int(_f(item.get("carry_forward_credit_quantity"))),
                buy_price=_f(item.get("credit_price")),
                sell_price=_f(item.get("debit_price")),
                pnl=_f(item.get("realised_pnl")),
                unrealised=0.0,
                realised=_f(item.get("realised_pnl")),
            ))
        return positions

    # ------------------------------------------------------------------
    # Not yet mapped — degrade gracefully (never fabricate a response)
    # ------------------------------------------------------------------

    def get_orders(self) -> list[Order]:
        return []

    def get_trades(self) -> list[Trade]:
        return []

    def get_margins(self) -> Margins:
        return Margins(available_cash=0.0, used_margin=0.0, payin=0.0, payout=0.0, net=0.0)

    def get_gtts(self) -> list[GTT]:
        return []

    def parse_history_export(self, file: IO[bytes]) -> list[Trade]:
        # Groww console-export column mapping not yet verified — return nothing
        # rather than mis-parse. Forward-accumulation (Mirror) is a follow-up.
        return []
