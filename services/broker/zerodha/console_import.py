"""
Zerodha Console tradebook parser — P1.2.

Parses the XLSX or CSV tradebook downloaded from:
  console.zerodha.com → Reports → Tradebook → Download

Expected Console columns (as of 2024-2026):
  symbol / ISIN / trade_date / exchange / segment / series /
  trade_type / quantity / price / trade_id / order_id /
  order_execution_time

Returns (trades: list[Trade], errors: list[str]).
Row-level errors are collected rather than aborting the whole file,
so the caller can show a partial-success summary to the user.
"""

from __future__ import annotations

import datetime
import io
import logging
from typing import Optional

from services.broker.types import Trade

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Column-name aliases (after normalise: strip, lowercase, spaces→underscores)
# ---------------------------------------------------------------------------

_COL_ALIASES: dict[str, str] = {
    # symbol
    "symbol": "symbol",
    "tradingsymbol": "symbol",
    "scrip_name": "symbol",
    # isin
    "isin": "isin",
    # date
    "trade_date": "trade_date",
    "date": "trade_date",
    # exchange / segment / series
    "exchange": "exchange",
    "segment": "segment",
    "series": "series",
    # trade type
    "trade_type": "trade_type",
    "type": "trade_type",
    "buy/sell": "trade_type",
    "transaction_type": "trade_type",
    # quantity
    "quantity": "quantity",
    "qty": "quantity",
    # price
    "price": "price",
    "trade_price": "price",
    # trade id
    "trade_id": "trade_id",
    "trade_no": "trade_id",
    "trade_no.": "trade_id",
    # order id
    "order_id": "order_id",
    "order_no": "order_id",
    "order_no.": "order_id",
    # execution timestamp (preferred over trade_date for sub-day precision)
    "order_execution_time": "order_execution_time",
    "execution_time": "order_execution_time",
    "trade_time": "order_execution_time",
}

_PAGE_SIZE = 50   # for GET /portfolio/history pagination (used by the router)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_tradebook(content: bytes, filename: str) -> tuple[list[Trade], list[str]]:
    """Parse a Zerodha Console tradebook export (XLSX or CSV).

    Args:
        content:  Raw file bytes.
        filename: Original filename — used to detect format (.xlsx vs .csv).

    Returns:
        (trades, errors) — parsed Trade objects and human-readable row errors.
        The caller decides whether to abort or accept the partial result.
    """
    fname = (filename or "").lower().strip()
    if fname.endswith(".csv"):
        return _parse_csv(content)
    return _parse_xlsx(content)


# ---------------------------------------------------------------------------
# Format-specific readers
# ---------------------------------------------------------------------------

def _parse_xlsx(content: bytes) -> tuple[list[Trade], list[str]]:
    try:
        import pandas as pd
    except ImportError:
        return [], ["pandas is required (pip install pandas openpyxl)"]
    try:
        # Zerodha Console XLSX has metadata rows before the real header.
        # Read without a header first to locate the actual column-name row.
        raw = pd.read_excel(io.BytesIO(content), sheet_name=0, engine="openpyxl", header=None)
        header_row = _find_header_row(raw)
        buf = io.BytesIO(content)
        if header_row is not None and header_row > 0:
            df = pd.read_excel(buf, sheet_name=0, engine="openpyxl", header=header_row)
        else:
            buf.seek(0)
            df = pd.read_excel(buf, sheet_name=0, engine="openpyxl")
    except Exception as exc:
        return [], [f"Could not read XLSX: {exc}"]
    return _parse_df(df, "xlsx")


def _find_header_row(raw_df) -> int | None:
    """Return the 0-based row index that contains the real column headers."""
    _HEADER_MARKERS = {"symbol", "trade_date", "trade date", "isin", "trade type", "tradingsymbol"}
    for i, row in raw_df.iterrows():
        vals = {str(v).strip().lower() for v in row if str(v).strip().lower() not in ("nan", "")}
        if vals & _HEADER_MARKERS:
            return int(i)
    return None


def _parse_csv(content: bytes) -> tuple[list[Trade], list[str]]:
    try:
        import pandas as pd
    except ImportError:
        return [], ["pandas is required (pip install pandas)"]
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(content), encoding=enc)
            return _parse_df(df, "csv")
        except UnicodeDecodeError:
            continue
        except Exception as exc:
            return [], [f"Could not read CSV ({enc}): {exc}"]
    return [], ["Could not decode CSV — try re-saving as UTF-8 from Excel"]


# ---------------------------------------------------------------------------
# DataFrame → Trade objects
# ---------------------------------------------------------------------------

def _parse_df(df, fmt: str) -> tuple[list[Trade], list[str]]:
    # Normalise column names
    df = df.copy()
    df.columns = [_normalise_col(c) for c in df.columns]
    df = df.rename(columns=_COL_ALIASES)

    # Drop completely empty rows (trailing blank rows in XLSX exports)
    df = df.dropna(how="all")

    if df.empty:
        return [], [f"File contains no data rows ({fmt})"]

    trades: list[Trade] = []
    errors: list[str] = []

    for i, row in df.iterrows():
        row_num = int(i) + 2  # header is row 1; df index is 0-based
        try:
            trade = _row_to_trade(row, row_num)
            if trade is not None:
                trades.append(trade)
        except Exception as exc:
            errors.append(f"Row {row_num}: {exc}")

    return trades, errors


def _row_to_trade(row, row_num: int) -> Optional[Trade]:
    """Convert one DataFrame row to a Trade DTO.  Returns None for repeat-header rows."""
    symbol = str(row.get("symbol", "")).strip()
    if not symbol or symbol.lower() in {"symbol", "tradingsymbol", "scrip_name", "nan", ""}:
        return None  # Console sometimes embeds a repeat header mid-sheet

    trade_type = str(row.get("trade_type", "")).strip().upper()
    if trade_type not in {"BUY", "SELL", "B", "S"}:
        raise ValueError(f"Unknown trade_type {trade_type!r}")
    side = "BUY" if trade_type in {"BUY", "B"} else "SELL"

    qty_raw = row.get("quantity", None)
    if qty_raw is None or str(qty_raw).strip() in {"", "nan"}:
        raise ValueError("Missing quantity")
    try:
        qty = int(float(qty_raw))
    except (ValueError, TypeError):
        raise ValueError(f"Invalid quantity {qty_raw!r}")
    if qty <= 0:
        raise ValueError(f"Quantity must be positive, got {qty}")

    price_raw = row.get("price", None)
    if price_raw is None or str(price_raw).strip() in {"", "nan"}:
        raise ValueError("Missing price")
    try:
        price = float(price_raw)
    except (ValueError, TypeError):
        raise ValueError(f"Invalid price {price_raw!r}")
    if price < 0:
        raise ValueError(f"Price cannot be negative, got {price}")

    # Prefer execution timestamp; fall back to trade date
    ts_raw = row.get("order_execution_time") or row.get("trade_date")
    ts = _parse_ts(ts_raw)
    if ts is None:
        raise ValueError(f"Could not parse timestamp {ts_raw!r}")

    exchange = str(row.get("exchange", "NSE")).strip() or "NSE"
    trade_id = str(row.get("trade_id", "")).strip()
    order_id = str(row.get("order_id", "")).strip()
    # Replace pandas NaN strings
    trade_id = "" if trade_id in {"nan", "None"} else trade_id
    order_id = "" if order_id in {"nan", "None"} else order_id

    return Trade(
        trade_id=trade_id,
        order_id=order_id,
        symbol=symbol,
        exchange=exchange,
        transaction_type=side,
        product="CNC",
        quantity=qty,
        price=price,
        trade_ts=ts,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalise_col(name) -> str:
    return str(name).strip().lower().replace(" ", "_").replace("-", "_").replace("/", "_").rstrip(".")


def _parse_ts(value) -> Optional[datetime.datetime]:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value
    s = str(value).strip()
    if s in {"", "nan", "None", "NaT"}:
        return None
    # Try pandas Timestamp (has .to_pydatetime)
    try:
        return value.to_pydatetime()  # type: ignore[union-attr]
    except AttributeError:
        pass
    # Common Console formats
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%d-%m-%Y %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%m/%d/%Y",
    ):
        try:
            return datetime.datetime.strptime(s, fmt)
        except ValueError:
            continue
    try:
        return datetime.datetime.fromisoformat(s)
    except Exception:
        return None
