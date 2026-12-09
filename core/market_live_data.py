"""
Unified market data interface
-----------------------------

Provides:
- resolve_current_price() → LIVE → CACHED_LIVE → OFFLINE
- fetch_live_price()      → Zerodha LTP
- get_offline_price()     → historical EOD close
- get_actual_prices()     → future outcome price (offline, backtests)
"""

from core.zerodha_client import get_kite_client
from storage.db import fetchall, execute
import pandas as pd
import logging
from typing import Optional, Tuple
from datetime import datetime

logger = logging.getLogger("core.market_data")

# -----------------------------
# LIVE PRICE (Zerodha wrapper)
# -----------------------------


def fetch_live_price(symbol: str) -> float:
    kite = get_kite_client()

    instrument = f"NSE:{symbol}"
    data = kite.ltp([instrument])

    price = data[instrument]["last_price"]

    logger.info(f"[LIVE_PRICE] {symbol} = {price}")
    return float(price)


def get_live_price(symbol: str) -> Optional[float]:
    try:
        price = fetch_live_price(symbol)
        if price and price > 0:
            return float(price)
    except Exception as e:
        logger.warning(f"[LIVE] Failed for {symbol}: {e}")
    return None


# -----------------------------
# RESOLVE CURRENT PRICE
# -----------------------------

def resolve_current_price(
    symbol: str,
    offline_price: float
) -> Tuple[float, str]:
    """
    Resolution order:
    1. LIVE (Zerodha)
    2. CACHED_LIVE (DB)
    3. OFFLINE (EOD close)

    Always returns a valid price.
    """

    # 1️⃣ Try LIVE
    live_price = get_live_price(symbol)
    if live_price:
        execute(
            """
            INSERT INTO live_price_cache (symbol, price, source, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                price=excluded.price,
                source=excluded.source,
                updated_at=excluded.updated_at
            """,
            (symbol, live_price, "LIVE", datetime.utcnow())
        )
        return live_price, "LIVE"

    # 2️⃣ Try cached live
    row = fetchall(
        "SELECT price FROM live_price_cache WHERE symbol = ?",
        (symbol,)
    )
    if row:
        return float(row[0]), "CACHED_LIVE"

    # 3️⃣ Offline fallback
    return float(offline_price), "OFFLINE"


# -----------------------------
# OFFLINE HISTORICAL PRICE
# -----------------------------

def get_offline_price(
    symbol: str,
    date: pd.Timestamp,
    price_col: str,
    data_source: pd.DataFrame
) -> Optional[float]:
    row = data_source.loc[data_source["date"] == date]
    if row.empty:
        return None
    return float(row.iloc[0][price_col])


# -----------------------------
# HORIZON FUTURE PRICE (OUTCOME)
# -----------------------------

def get_actual_prices(
    symbol: str,
    date: pd.Timestamp,
    horizon_days: int,
    price_col: str,
    data_source: pd.DataFrame
) -> Optional[float]:
    idx = data_source.index[data_source['date'] == date]

    if not idx.any():
        return None

    target_idx = idx[0] + horizon_days
    if target_idx >= len(data_source):
        return None

    return float(data_source.iloc[target_idx][price_col])
