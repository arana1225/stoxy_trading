import os
import pandas as pd
import time
import requests
# Global cache to avoid re-loading CSV repeatedly
_instruments_df = None

def load_instruments_csv(path=None):
    """
    Loads (and caches) the Zerodha instruments.csv from disk.
    Downloads if not present.
    """
    global _instruments_df
    if _instruments_df is not None:
        return _instruments_df

    # If path not given, look for a standard path or env variable
    path = path or os.getenv("ZERODHA_INSTRUMENTS_CSV") or "data/instruments.csv"
    if not os.path.exists(path):
        # Download if not present
        from .zerodha_utils import fetch_instruments_csv
        fetch_instruments_csv(dest=path)
    _instruments_df = pd.read_csv(path)
    return _instruments_df

def get_instrument_token(symbol, exchange="NSE", csv_path=None):
    """
    Returns the instrument_token for a trading symbol (e.g., RELIANCE).
    Loads instruments file if needed. Case-sensitive by default.
    """
    df = load_instruments_csv(csv_path)
    df = df[df["exchange"] == exchange]
    match = df[df["tradingsymbol"] == symbol]
    if match.empty:
        raise ValueError(f"Symbol '{symbol}' not found in Zerodha instruments CSV for {exchange}")
    return int(match["instrument_token"].iloc[0])

def rate_limited_fetch(fn, *args, max_retries=3, backoff=1.0, **kwargs):
    """
    Generic rate-limiter: Retries on HTTP 429 or network errors.
    """
    for attempt in range(1, max_retries + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            # Customize for HTTP 429 or connection errors if needed
            if ("429" in str(e) or "rate limit" in str(e).lower()) and attempt < max_retries:
                time.sleep(backoff * attempt)
                continue
            raise

def get_instrument_tokens_map(underlyings, instruments_path=None):
    df = load_instruments_csv(path=instruments_path)
    tokens_map = {}
    for symbol in underlyings:
        match = df[df["tradingsymbol"] == symbol]
        if not match.empty:
            tokens_map[symbol] = int(match.iloc[0]["instrument_token"])
        else:
            raise ValueError(f"Symbol {symbol} not found in instruments.csv")
    return tokens_map


def fetch_instruments_csv(dest="data/instruments.csv"):
    """
    Downloads Zerodha instruments.csv to `dest`.
    """
    url = "https://api.kite.trade/instruments"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    with open(dest, "wb") as f:
        f.write(resp.content)

