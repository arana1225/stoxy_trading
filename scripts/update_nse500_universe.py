"""
Download NSE 500 constituents from NSE archives and save to config/nse500_symbols.json.
Run: python -m scripts.update_nse500_universe
"""
from __future__ import annotations
import csv
import json
import logging
import sys
from io import StringIO
from pathlib import Path

import requests

logger = logging.getLogger("stoxy.update_nse500")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

_NSE_ARCHIVES_URL = (
    "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
)
_OUTPUT_PATH = Path("config/nse500_symbols.json")
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

_FALLBACK_SYMBOLS = [
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "HINDUNILVR", "ITC",
    "SBIN", "BAJFINANCE", "BHARTIARTL", "KOTAKBANK", "AXISBANK", "LT",
    "ASIANPAINT", "MARUTI", "SUNPHARMA", "TITAN", "ULTRACEMCO", "WIPRO",
    "NESTLE", "POWERGRID", "NTPC", "TECHM", "HCLTECH", "JSWSTEEL",
    "TATAMOTORS", "ADANIENT", "ADANIGREEN", "ADANIPORTS", "ONGC", "COALINDIA",
    "DIVISLAB", "DRREDDY", "CIPLA", "BAJAJFINSV", "BAJAJ-AUTO", "EICHERMOT",
    "SHREECEM", "HEROMOTOCO", "APOLLOHOSP", "TATACONSUM", "BRITANNIA", "DABUR",
    "PIDILITIND", "MARICO", "GODREJCP", "BERGERPAINTS", "COLPAL", "PGHH",
    "MUTHOOTFIN", "PAGEIND", "TORNTPHARM", "BIOCON", "GLENMARK", "LUPIN",
    "CADILAHC", "AUROPHARMA", "ALKEM", "IPCALAB", "NATCOPHARM", "ABBINDIA",
    "PFIZER", "GLAXO", "SANOFI", "ASTRAL", "SUPREMEIND", "POLYCAB", "KEI",
    "HAVELLS", "VOLTAS", "BLUESTARCO", "CROMPTON", "AMBER", "DIXON",
    "KANSAINER", "AKZONOBEL", "INDIGO", "IRCTC", "CONCOR", "GMRINFRA",
    "L&TFH", "MFSL", "HDFCLIFE", "SBILIFE", "ICICIPRULI", "BAJAJHLDNG",
    "CHOLAFIN", "M&MFIN", "SHRIRAMFIN", "PNBHOUSING", "CANFINHOME", "AAVAS",
    "REPCO", "HOMEFRST", "EDELWEISS", "MOTILALOFS", "ANGELONE",
]


def fetch_nse500_symbols() -> list[str]:
    """Fetch NSE 500 symbol list from NSE archives CSV. Returns list of NSE symbols."""
    r = requests.get(_NSE_ARCHIVES_URL, headers=_HEADERS, timeout=30)
    r.raise_for_status()
    reader = csv.DictReader(StringIO(r.text))
    symbols = []
    for row in reader:
        sym = (row.get("Symbol") or "").strip().upper()
        if sym:
            symbols.append(sym)
    return symbols


def main() -> int:
    logger.info("Fetching NSE 500 constituents from %s", _NSE_ARCHIVES_URL)
    try:
        symbols = fetch_nse500_symbols()
    except Exception as exc:
        logger.error("Failed to fetch NSE 500 from primary URL: %s", exc)
        logger.warning("Using fallback symbol list (%d symbols)", len(_FALLBACK_SYMBOLS))
        symbols = _FALLBACK_SYMBOLS

    if len(symbols) < 400:
        logger.error("Unexpectedly few symbols: %d — aborting", len(symbols))
        return 1

    _OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    _OUTPUT_PATH.write_text(json.dumps(symbols, indent=2))
    logger.info("Saved %d symbols to %s", len(symbols), _OUTPUT_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
