"""
BaseBrokerClient — the broker-agnostic interface.

Every adapter (Zerodha, Upstox, …) subclasses this and implements all
abstract methods. Nothing above services/broker/ imports any adapter
directly; use get_broker_client() from services/broker/__init__.py.
"""

from __future__ import annotations

import datetime
from abc import ABC, abstractmethod
from typing import IO

from services.broker.types import (
    GTT,
    Holding,
    Margins,
    Order,
    Position,
    TokenBundle,
    Trade,
)


class BaseBrokerClient(ABC):
    """Abstract base for all broker adapters.

    Capability flags describe which optional features the adapter supports.
    Dependent features degrade gracefully when a flag is False:
      - has_history_api=False  → require manual Console export
      - supports_postback=False → fall back to 5-min polling
      - supports_websocket=False → no real-time tick stream
    """

    # ---------- capability flags (override in subclasses) ----------
    has_history_api: bool = False
    supports_postback: bool = False
    supports_websocket: bool = False
    token_lifetime: datetime.timedelta | None = None  # None = indefinite

    # ---------- OAuth / token lifecycle ----------

    @abstractmethod
    def get_oauth_url(self, state: str) -> str:
        """Return the broker login URL with the CSRF state embedded."""

    @abstractmethod
    def exchange_token(self, request_token: str) -> TokenBundle:
        """Exchange a one-time request_token for long-lived credentials."""

    @abstractmethod
    def refresh_token(self, account: dict) -> TokenBundle:
        """Obtain fresh credentials for an existing account row.

        account is the raw dict from user_broker_accounts (with decrypted
        token injected by the caller — the vault handles decryption).
        """

    # ---------- portfolio data ----------

    @abstractmethod
    def get_holdings(self) -> list[Holding]:
        """Return all long-term equity holdings (CNC positions)."""

    @abstractmethod
    def get_positions(self) -> list[Position]:
        """Return all intraday / open overnight positions."""

    @abstractmethod
    def get_orders(self) -> list[Order]:
        """Return today's order book (all statuses)."""

    @abstractmethod
    def get_trades(self) -> list[Trade]:
        """Return today's executed trades."""

    @abstractmethod
    def get_margins(self) -> Margins:
        """Return current margin / fund availability."""

    @abstractmethod
    def get_gtts(self) -> list[GTT]:
        """Return active Good-Till-Triggered orders."""

    # ---------- historical trade import (manual-export path) ----------

    @abstractmethod
    def parse_history_export(self, file: IO[bytes]) -> list[Trade]:
        """Parse a broker-format XLSX/CSV console export into Trade DTOs.

        Used for onboarding historical data when has_history_api=False.
        """
