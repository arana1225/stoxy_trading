"""
Rate-limited Zerodha adapter that implements BaseBrokerClient.

Rate-limit budget (§2.4): 3 req/sec per app (not per user).
  60% reactive (user-triggered) → 1.8 req/sec
  30% scheduled (EOD/sync)      → 0.9 req/sec
  10% retry buffer               → 0.3 req/sec
All user-facing calls go through _call() which acquires a token from the
shared process-level token bucket before each Kite SDK call.

SECURITY: access_token is passed in at construction time from the vault.
It is never logged here.
"""

from __future__ import annotations

import datetime
import io
import logging
import os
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


class AuthExpiredError(Exception):
    """Raised when the Kite access token has expired or is invalid (F-044)."""


# ---------------------------------------------------------------------------
# Shared token-bucket rate limiter (3 req/sec; process-level)
# ---------------------------------------------------------------------------

class _TokenBucket:
    """Thread-safe token bucket: capacity=3, refill rate=3/sec."""

    def __init__(self, rate: float = 3.0, capacity: float = 3.0) -> None:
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
                elapsed = now - self._last
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                self._last = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return True
            wait = 1.0 / self._rate
            if time.monotonic() + wait > deadline:
                return False
            time.sleep(wait)


_RATE_LIMITER = _TokenBucket(rate=3.0, capacity=3.0)


# ---------------------------------------------------------------------------
# ZerodhaClient
# ---------------------------------------------------------------------------

class ZerodhaClient(BaseBrokerClient):
    """Zerodha adapter backed by the official kiteconnect SDK."""

    has_history_api: bool = False       # No historical-trades REST API
    supports_postback: bool = True
    supports_websocket: bool = True
    token_lifetime: datetime.timedelta = datetime.timedelta(hours=24)

    def __init__(self, token_bundle: Optional[TokenBundle] = None) -> None:
        self._bundle = token_bundle
        self._kite = None  # lazy; created on first call needing live API

    def _get_kite(self):
        """Return an initialised KiteConnect instance (lazy init)."""
        if self._kite is not None:
            return self._kite
        if self._bundle is None:
            raise RuntimeError(
                "ZerodhaClient has no token — call get_broker_client() with a valid TokenBundle."
            )
        from kiteconnect import KiteConnect  # type: ignore[import]
        api_key = os.getenv("STOXY_KITE_API_KEY", "")
        kite = KiteConnect(api_key=api_key)
        kite.set_access_token(self._bundle.access_token)
        self._kite = kite
        return kite

    def _call(self, fn, *args, **kwargs):
        """Execute fn(*args, **kwargs) after acquiring a rate-limiter token.

        Raises AuthExpiredError (instead of raw KiteException/TokenException)
        when Kite returns a 401 or access-token error, so callers can surface
        a reconnect card rather than letting Sonnet hallucinate portfolio values.
        """
        if not _RATE_LIMITER.acquire(timeout=30.0):
            raise RuntimeError("Kite rate-limiter timeout — too many requests in flight.")
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            msg = str(exc).lower()
            # Detect Kite 401 / TokenException by message content (kiteconnect raises
            # kiteconnect.exceptions.TokenException for invalid/expired tokens).
            if (
                "tokenexception" in type(exc).__name__.lower()
                or "access_token" in msg
                or "invalid token" in msg
                or "token has expired" in msg
                or "token is invalid" in msg
            ):
                raise AuthExpiredError(
                    f"Kite token expired or invalid: {exc}"
                ) from exc
            raise

    # ------------------------------------------------------------------
    # OAuth (delegates to ZerodhaOAuth for URL building)
    # ------------------------------------------------------------------

    def get_oauth_url(self, state: str) -> str:
        from services.broker.zerodha.oauth import ZerodhaOAuth
        return ZerodhaOAuth().get_login_url(state)

    def exchange_token(self, request_token: str) -> TokenBundle:
        from services.broker.zerodha.oauth import ZerodhaOAuth
        return ZerodhaOAuth().exchange_token(request_token)

    def refresh_token(self, account: dict) -> TokenBundle:
        raise NotImplementedError(
            "Zerodha does not support programmatic token refresh. "
            "Re-auth requires a new OAuth round-trip (/broker/zerodha/reauth)."
        )

    # ------------------------------------------------------------------
    # Portfolio data
    # ------------------------------------------------------------------

    def get_holdings(self) -> list[Holding]:
        kite = self._get_kite()
        raw = self._call(kite.holdings)
        return [
            Holding(
                symbol=h["tradingsymbol"],
                exchange=h["exchange"],
                isin=h.get("isin"),
                quantity=float(h["quantity"]),
                avg_price=float(h["average_price"]),
                last_price=float(h["last_price"]),
                pnl=float(h["pnl"]),
                day_change=float(h.get("day_change", 0)),
                tradingsymbol=h["tradingsymbol"],
            )
            for h in raw
        ]

    def get_positions(self) -> list[Position]:
        kite = self._get_kite()
        raw = self._call(kite.positions)
        combined = raw.get("net", []) + raw.get("day", [])
        # dedup by tradingsymbol + product
        seen: set[tuple] = set()
        result: list[Position] = []
        for p in combined:
            key = (p["tradingsymbol"], p["product"])
            if key in seen:
                continue
            seen.add(key)
            result.append(Position(
                symbol=p["tradingsymbol"],
                exchange=p["exchange"],
                product=p["product"],
                quantity=int(p["quantity"]),
                overnight_quantity=int(p.get("overnight_quantity", 0)),
                buy_price=float(p.get("buy_price", 0)),
                sell_price=float(p.get("sell_price", 0)),
                pnl=float(p.get("pnl", 0)),
                unrealised=float(p.get("unrealised", 0)),
                realised=float(p.get("realised", 0)),
            ))
        return result

    def get_orders(self) -> list[Order]:
        kite = self._get_kite()
        raw = self._call(kite.orders)
        result: list[Order] = []
        for o in raw:
            result.append(Order(
                order_id=o["order_id"],
                symbol=o["tradingsymbol"],
                exchange=o["exchange"],
                transaction_type=o["transaction_type"],
                order_type=o["order_type"],
                product=o["product"],
                quantity=int(o["quantity"]),
                price=float(o.get("price", 0)),
                trigger_price=float(o.get("trigger_price", 0)),
                status=o["status"],
                status_message=o.get("status_message"),
                placed_at=_parse_ts(o.get("order_timestamp")),
                filled_at=_parse_ts(o.get("exchange_timestamp")),
                average_price=float(o.get("average_price", 0)),
                filled_quantity=int(o.get("filled_quantity", 0)),
                pending_quantity=int(o.get("pending_quantity", 0)),
                tag=o.get("tag"),
            ))
        return result

    def get_trades(self) -> list[Trade]:
        kite = self._get_kite()
        raw = self._call(kite.trades)
        result: list[Trade] = []
        for t in raw:
            result.append(Trade(
                trade_id=t["trade_id"],
                order_id=t["order_id"],
                symbol=t["tradingsymbol"],
                exchange=t["exchange"],
                transaction_type=t["transaction_type"],
                product=t["product"],
                quantity=int(t["quantity"]),
                price=float(t["average_price"]),
                trade_ts=_parse_ts(t.get("fill_timestamp")) or datetime.datetime.utcnow(),
            ))
        return result

    def get_margins(self) -> Margins:
        kite = self._get_kite()
        raw = self._call(kite.margins)
        eq = raw.get("equity", {})
        return Margins(
            available_cash=float(eq.get("available", {}).get("cash", 0)),
            used_margin=float(eq.get("utilised", {}).get("debits", 0)),
            payin=float(eq.get("available", {}).get("intraday_payin", 0)),
            payout=float(eq.get("utilised", {}).get("payout", 0)),
            net=float(eq.get("net", 0)),
            collateral=float(eq.get("available", {}).get("collateral", 0)),
            intraday_payin=float(eq.get("available", {}).get("intraday_payin", 0)),
        )

    def get_gtts(self) -> list[GTT]:
        kite = self._get_kite()
        raw = self._call(kite.get_gtts)
        result: list[GTT] = []
        for g in raw:
            result.append(GTT(
                trigger_id=g["id"],
                symbol=g["condition"]["tradingsymbol"],
                exchange=g["condition"]["exchange"],
                trigger_type=g["type"],
                status=g["status"],
                condition=g["condition"],
                orders=g.get("orders", []),
                created_at=_parse_ts(g.get("created_at")),
            ))
        return result

    # ------------------------------------------------------------------
    # Zerodha Coin — Mutual Fund methods
    # ------------------------------------------------------------------

    def get_mf_holdings(self) -> list[dict]:
        """
        Return Coin mutual-fund holdings via Kite MF API.
        Each entry: {fund_name, isin, folio, nav, units, last_price, pnl, average_price, ...}
        Returns empty list if the Kite API is unavailable or the account has no MF holdings.
        """
        kite = self._get_kite()
        try:
            raw = self._call(kite.mf_holdings)
            return raw if isinstance(raw, list) else []
        except Exception as exc:
            logger.debug("get_mf_holdings: %s", exc)
            return []

    def get_mf_sips(self) -> list[dict]:
        """
        Return active Coin SIPs.
        Each entry: {fund_name, isin, folio, frequency, instalment_amount, next_instalment_date,
                     dividend_type, status, ...}
        Returns empty list if unavailable.
        """
        kite = self._get_kite()
        try:
            raw = self._call(kite.mf_sips)
            return raw if isinstance(raw, list) else []
        except Exception as exc:
            logger.debug("get_mf_sips: %s", exc)
            return []

    # ------------------------------------------------------------------
    # Console export parser (Zerodha XLSX format)
    # ------------------------------------------------------------------

    def parse_history_export(self, file: IO[bytes]) -> list[Trade]:
        """Parse a Zerodha Console XLSX trade history export.

        Expected columns (Zerodha Console format as of 2024):
          symbol, ISIN, trade_date, exchange, segment, series,
          trade_type, quantity, price, trade_id, order_id, order_execution_time
        """
        import pandas as pd  # already in requirements
        try:
            df = pd.read_excel(io.BytesIO(file.read()), sheet_name=0)
        except Exception as exc:
            raise ValueError(f"Could not parse XLSX: {exc}") from exc

        df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
        trades: list[Trade] = []
        for _, row in df.iterrows():
            try:
                side = "buy" if str(row.get("trade_type", "")).upper() == "BUY" else "sell"
                ts = _parse_ts(row.get("order_execution_time") or row.get("trade_date"))
                trades.append(Trade(
                    trade_id=str(row.get("trade_id", "")),
                    order_id=str(row.get("order_id", "")),
                    symbol=str(row.get("symbol", "")),
                    exchange=str(row.get("exchange", "NSE")),
                    transaction_type=side.upper(),
                    product="CNC",
                    quantity=int(float(row.get("quantity", 0))),
                    price=float(row.get("price", 0)),
                    trade_ts=ts or datetime.datetime.utcnow(),
                ))
            except Exception as exc:
                logger.warning("Skipping row in history export: %s", exc)
        return trades


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_ts(value) -> Optional[datetime.datetime]:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value
    try:
        return datetime.datetime.fromisoformat(str(value))
    except Exception:
        return None
