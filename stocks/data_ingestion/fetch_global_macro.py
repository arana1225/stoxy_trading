"""
Global Macro Fetcher (yfinance)
--------------------------------
Fetches USD/INR daily exchange rate and NASDAQ Composite index from Yahoo Finance
and writes to stocks/outputs/macro/global_macro.parquet.

These are critical features for Indian IT stocks (TCS, INFY, HCLTECH) that derive
a significant portion of revenue in USD and correlate strongly with global tech sentiment.

Usage
-----
    python -m stocks.data_ingestion.fetch_global_macro
    # or from pipeline:
    from stocks.data_ingestion.fetch_global_macro import batch_fetch_global_macro
    batch_fetch_global_macro()

Output parquet: stocks/outputs/macro/global_macro.parquet

Columns:
    date                — trading date (NSE calendar)
    usdinr_close        — USD/INR closing rate
    usdinr_1d_return    — 1-day log return of USD/INR (t-1 lag applied in features)
    usdinr_5d_return    — 5-day log return of USD/INR
    nasdaq_close        — NASDAQ Composite closing price
    nasdaq_1d_return    — 1-day log return of NASDAQ
    nasdaq_5d_return    — 5-day log return of NASDAQ
    fetched_at          — UTC timestamp

Feature merge note
    Left-join global_macro.parquet on `date` with a 1-day lag into symbol
    feature frames to avoid lookahead bias. Column names in features prefixed
    `macro_global_*`.
"""

import json
import os
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional

import numpy as np
import pandas as pd

from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.fetch_global_macro")

_OUTPUT_FILENAME = "global_macro.parquet"

_TICKERS = {
    "usdinr": "USDINR=X",
    "nasdaq": "^IXIC",
}

# Additional tickers fetched only for the global snapshot (not wired into ML features)
_INDEX_TICKERS = {
    "gift_nifty": "^NSEI",   # NIFTY proxy until a live Gift Nifty feed is available
    "dow": "^DJI",
    "sp500": "^GSPC",
    "nikkei": "^N225",
    "hang_seng": "^HSI",
}

_SNAPSHOT_FILENAME = "global_snapshot.json"

_LOOKBACK_DAYS = 400


def _fetch_series(ticker_symbol: str, period_days: int, name: str) -> Optional[pd.DataFrame]:
    """Fetch daily OHLCV for a yfinance ticker and return a close-price DataFrame."""
    try:
        import yfinance as yf
    except ImportError:
        logger.error("[GLOBAL-MACRO] yfinance not installed — cannot fetch %s", name)
        return None

    start = (datetime.now() - timedelta(days=period_days)).strftime("%Y-%m-%d")
    end = datetime.now().strftime("%Y-%m-%d")

    try:
        df = yf.download(ticker_symbol, start=start, end=end, auto_adjust=True, progress=False)
        if df.empty:
            logger.warning("[GLOBAL-MACRO] yfinance returned empty data for %s (%s)", name, ticker_symbol)
            return None
        df = df[["Close"]].copy()
        df.columns = [f"{name}_close"]
        df.index = pd.to_datetime(df.index).normalize()
        df.index.name = "date"
        df = df.reset_index()
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
        df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
        logger.info("[GLOBAL-MACRO] fetched %d rows for %s (%s)", len(df), name, ticker_symbol)
        return df
    except Exception as exc:
        logger.warning("[GLOBAL-MACRO] failed to fetch %s (%s): %s", name, ticker_symbol, exc)
        return None


def fetch_global_macro(lookback_days: int = _LOOKBACK_DAYS) -> Optional[pd.DataFrame]:
    """
    Fetch USD/INR and NASDAQ daily data and compute log returns.
    Returns a DataFrame with one row per calendar day that has data, or None on failure.
    """
    usdinr_df = _fetch_series(_TICKERS["usdinr"], lookback_days, "usdinr")
    nasdaq_df = _fetch_series(_TICKERS["nasdaq"], lookback_days, "nasdaq")

    if usdinr_df is None and nasdaq_df is None:
        logger.warning("[GLOBAL-MACRO] both fetches failed — nothing to save")
        return None

    # Merge on date (outer join so we keep all dates from either series)
    if usdinr_df is not None and nasdaq_df is not None:
        df = pd.merge(usdinr_df, nasdaq_df, on="date", how="outer").sort_values("date").reset_index(drop=True)
    elif usdinr_df is not None:
        df = usdinr_df
    else:
        df = nasdaq_df

    # Compute log returns; shift(1) makes return[t] = log(close[t]/close[t-1])
    for name in ["usdinr", "nasdaq"]:
        close_col = f"{name}_close"
        if close_col in df.columns:
            log_close = np.log(df[close_col].replace(0, np.nan))
            df[f"{name}_1d_return"] = log_close.diff(1)
            df[f"{name}_5d_return"] = log_close.diff(5)

    df["fetched_at"] = datetime.now(timezone.utc).isoformat()

    return df


def _fetch_index_snapshot(ticker: str, name: str) -> Optional[dict]:
    """Fetch latest close + 1-day % change for a single index ticker. Returns None on failure."""
    try:
        import yfinance as yf
    except ImportError:
        return None
    try:
        df = yf.download(ticker, period="5d", auto_adjust=True, progress=False)
        if df.empty or len(df) < 2:
            return None
        closes = df["Close"].dropna()
        if len(closes) < 2:
            return None
        latest = float(closes.iloc[-1])
        prev = float(closes.iloc[-2])
        change_pct = round((latest - prev) / prev * 100, 2) if prev else None
        return {"name": name, "value": round(latest, 2), "change_pct": change_pct}
    except Exception as exc:
        logger.debug("[GLOBAL-MACRO] snapshot fetch failed for %s (%s): %s", name, ticker, exc)
        return None


def write_global_snapshot(macro_dir: str) -> None:
    """Write global_snapshot.json with Gift Nifty + major global indices for the Daily Brief."""
    gift_nifty = _fetch_index_snapshot(_INDEX_TICKERS["gift_nifty"], "Gift Nifty (proxy)")
    global_indices = []
    for key, ticker in _INDEX_TICKERS.items():
        if key == "gift_nifty":
            continue
        label = {"dow": "Dow Jones", "sp500": "S&P 500", "nikkei": "Nikkei 225", "hang_seng": "Hang Seng"}
        result = _fetch_index_snapshot(ticker, label.get(key, key))
        if result:
            global_indices.append(result)

    snapshot = {"gift_nifty": gift_nifty, "global_indices": global_indices}
    out_path = os.path.join(macro_dir, _SNAPSHOT_FILENAME)
    try:
        with open(out_path, "w") as f:
            json.dump(snapshot, f)
        logger.info("[GLOBAL-MACRO] wrote global snapshot → %s", out_path)
    except Exception as exc:
        logger.warning("[GLOBAL-MACRO] failed to write global snapshot: %s", exc)


def batch_fetch_global_macro(cfg: Optional[dict] = None) -> None:
    """
    Fetch global macro data and append new rows to stocks/outputs/macro/global_macro.parquet.
    Deduplicates on date — daily runs only append genuinely new rows.
    """
    cfg = cfg or load_stocks_config()
    macro_dir = os.path.join(cfg["output_dir"], "macro")
    os.makedirs(macro_dir, exist_ok=True)
    out_path = os.path.join(macro_dir, _OUTPUT_FILENAME)

    new_df = fetch_global_macro()
    if new_df is None or new_df.empty:
        logger.warning("[GLOBAL-MACRO] nothing fetched — parquet unchanged")
        return

    if os.path.exists(out_path):
        try:
            existing = pd.read_parquet(out_path)
            existing["date"] = pd.to_datetime(existing["date"], errors="coerce")
            combined = (
                pd.concat([existing, new_df], ignore_index=True)
                .drop_duplicates(subset=["date"], keep="last")
                .sort_values("date")
                .reset_index(drop=True)
            )
            new_rows = len(combined) - len(existing)
            combined.to_parquet(out_path, index=False)
            logger.info(
                "[GLOBAL-MACRO] appended %d new rows → %s (%d total)",
                new_rows, out_path, len(combined),
            )
        except Exception as exc:
            logger.warning("[GLOBAL-MACRO] merge failed (%s) — overwriting", exc)
            new_df.to_parquet(out_path, index=False)
    else:
        new_df.to_parquet(out_path, index=False)
        logger.info("[GLOBAL-MACRO] created %s (%d rows)", out_path, len(new_df))

    # Always refresh the snapshot JSON used by the Daily Brief
    write_global_snapshot(macro_dir)


if __name__ == "__main__":
    batch_fetch_global_macro()
