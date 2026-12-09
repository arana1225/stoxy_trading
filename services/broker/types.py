"""
Broker-neutral DTOs used by all adapters and every layer above services/broker/.
Adapters map vendor payloads → these types; nothing above this package imports
vendor-specific models.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class TokenBundle:
    """Decrypted live credentials returned from OAuth / refresh flows.

    Never persists at rest in plaintext — token_vault.py handles encryption
    before any DB write.  access_token/public_token are redacted in logs.
    """
    access_token: str
    public_token: Optional[str]
    broker_user_id: str
    expires_at: datetime.datetime
    login_time: Optional[datetime.datetime] = None


@dataclass
class Holding:
    symbol: str
    exchange: str
    isin: Optional[str]
    quantity: float
    avg_price: float
    last_price: float
    pnl: float
    day_change: float
    tradingsymbol: Optional[str] = None


@dataclass
class Position:
    symbol: str
    exchange: str
    product: str           # MIS / CNC / NRML
    quantity: int
    overnight_quantity: int
    buy_price: float
    sell_price: float
    pnl: float
    unrealised: float
    realised: float


@dataclass
class Order:
    order_id: str
    symbol: str
    exchange: str
    transaction_type: str  # BUY / SELL
    order_type: str        # MARKET / LIMIT / SL / SL-M
    product: str
    quantity: int
    price: float
    trigger_price: float
    status: str
    status_message: Optional[str]
    placed_at: Optional[datetime.datetime]
    filled_at: Optional[datetime.datetime]
    average_price: float
    filled_quantity: int
    pending_quantity: int
    tag: Optional[str] = None


@dataclass
class Trade:
    trade_id: str
    order_id: str
    symbol: str
    exchange: str
    transaction_type: str  # BUY / SELL
    product: str
    quantity: int
    price: float
    trade_ts: datetime.datetime
    brokerage: float = 0.0
    stt: float = 0.0
    stamp_duty: float = 0.0
    gst: float = 0.0
    other_charges: float = 0.0


@dataclass
class GTT:
    trigger_id: int
    symbol: str
    exchange: str
    trigger_type: str   # single / two-leg
    status: str
    condition: dict[str, Any]
    orders: list[dict[str, Any]] = field(default_factory=list)
    created_at: Optional[datetime.datetime] = None


@dataclass
class Margins:
    available_cash: float
    used_margin: float
    payin: float
    payout: float
    net: float
    collateral: float = 0.0
    intraday_payin: float = 0.0
