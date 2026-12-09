"""
Daily fundamentals ingestion — fetches P/E, revenue, ROE, EPS from yfinance
for each NSE 500 symbol and writes text chunks to the fundamentals FTS5 table.

Run: python -m scripts.ingest_fundamentals
Scheduled: daily after market close (~17:00 IST weekdays).
"""
from __future__ import annotations
import json
import logging
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger("stoxy.ingest_fundamentals")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

_DEFAULT_DB = Path(__file__).parent.parent / "storage" / "stoxy.db"
_NSE500_PATH = Path(__file__).parent.parent / "config" / "nse500_symbols.json"


def _fmt_inr(value: Optional[float]) -> str:
    """Format large INR values readably."""
    if value is None:
        return "N/A"
    if value >= 1e12:
        return f"₹{value / 1e12:.1f}T"
    if value >= 1e9:
        return f"₹{value / 1e9:.1f}B"
    if value >= 1e7:
        return f"₹{value / 1e7:.1f}Cr"
    return f"₹{value:,.0f}"


def _build_fundamental_body(symbol: str, info: dict) -> str:
    """Convert yfinance info dict into a searchable human-readable text chunk."""
    name = info.get("shortName") or symbol
    price = info.get("currentPrice")
    pe = info.get("trailingPE")
    fwd_pe = info.get("forwardPE")
    revenue = info.get("totalRevenue")
    rev_growth = info.get("revenueGrowth")
    roe = info.get("returnOnEquity")
    de = info.get("debtToEquity")
    mcap = info.get("marketCap")
    sector = info.get("sector") or "N/A"
    high52 = info.get("fiftyTwoWeekHigh")
    low52 = info.get("fiftyTwoWeekLow")

    parts = [f"{name} ({symbol}) — Fundamental Snapshot"]
    if price:
        parts.append(f"Price: ₹{price:,.1f}.")
    if mcap:
        parts.append(f"Market Cap: {_fmt_inr(mcap)}.")
    pe_str = f"P/E {pe:.1f}x" if pe else "P/E N/A"
    fpe_str = f"Forward P/E {fwd_pe:.1f}x" if fwd_pe else ""
    parts.append(f"Valuation: {pe_str}{', ' + fpe_str if fpe_str else ''}.")
    if revenue:
        rev_str = _fmt_inr(revenue)
        growth_str = f" (+{rev_growth*100:.1f}% YoY)" if rev_growth else ""
        parts.append(f"Revenue: {rev_str}{growth_str}.")
    if roe:
        parts.append(f"ROE: {roe*100:.1f}%.")
    if de:
        parts.append(f"Debt/Equity: {de:.1f}x.")
    if high52 and low52:
        parts.append(f"52-week range: ₹{low52:,.1f}–₹{high52:,.1f}.")
    parts.append(f"Sector: {sector}. Exchange: NSE.")
    return " ".join(parts)


def ingest_symbol_fundamentals(symbol: str, db_path: Optional[str] = None) -> int:
    """
    Fetch fundamentals for one symbol and write to fundamentals FTS5.
    Returns 1 if written, 0 on error or missing data.
    """
    try:
        import yfinance as yf
        ticker = yf.Ticker(f"{symbol}.NS")
        info = ticker.info or {}
        if not info.get("shortName") and not info.get("currentPrice"):
            logger.debug("No fundamentals data for %s", symbol)
            return 0
    except Exception as exc:
        logger.warning("yfinance fetch failed for %s: %s", symbol, exc)
        return 0

    body = _build_fundamental_body(symbol, info)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    title = f"{symbol} fundamental snapshot {today}"

    db = db_path or str(_DEFAULT_DB)
    try:
        conn = sqlite3.connect(db)
        conn.execute(
            "INSERT INTO fundamentals (id, symbol, as_of_date, title, body, source_id, safety_class)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), symbol.upper(), today, title, body, "yfinance", "clean"),
        )
        conn.commit()
        conn.close()
        return 1
    except Exception as exc:
        logger.warning("DB write failed for %s: %s", symbol, exc)
        return 0


def main() -> int:
    symbols: list[str] = []
    if _NSE500_PATH.exists():
        symbols = json.loads(_NSE500_PATH.read_text())
    else:
        logger.error("config/nse500_symbols.json not found — run scripts/update_nse500_universe first")
        return 1

    logger.info("Ingesting fundamentals for %d symbols", len(symbols))
    written = 0
    errors = 0
    for i, sym in enumerate(symbols):
        result = ingest_symbol_fundamentals(sym)
        written += result
        if not result:
            errors += 1
        if (i + 1) % 50 == 0:
            logger.info("Progress: %d/%d (written=%d, errors=%d)", i + 1, len(symbols), written, errors)

    logger.info("Done: written=%d, errors=%d out of %d", written, errors, len(symbols))
    return 0


if __name__ == "__main__":
    sys.exit(main())
