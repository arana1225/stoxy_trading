# File: intraday/data_ingestion/fetch_intraday_zerodha.py

import os
import pandas as pd
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.config import load_intraday_config
from core.logging_utils import setup_logging
from core.zerodha_utils import (
    get_kite_client,
    get_instrument_token,
    rate_limited_fetch,
)

def fetch_one_symbol(symbol: str, start: str, end: str, interval: str, out_dir: str, logger):
    """
    Fetch minute‐level OHLCV for one ticker from Zerodha and save as Parquet.
    """
    filepath = os.path.join(out_dir, f"{symbol}_{interval}.parquet")
    if os.path.exists(filepath):
        logger.debug(f"Skipping {symbol}: file exists at {filepath}")
        return symbol

    try:
        kite = get_kite_client()
        token = get_instrument_token(symbol)
        data = rate_limited_fetch(
            kite.historical_data,
            token,
            start,
            end,
            interval=interval,
            continuous=False
        )
        if not data:
            logger.warning(f"{symbol}: no data returned for {interval}")
            return symbol

        df = pd.DataFrame(data).rename(columns={"date": "Date"})
        df["Ticker"] = symbol
        df.to_parquet(filepath, index=False)
        logger.info(f"{symbol}: saved intraday → {filepath}")

    except Exception as e:
        logger.error(f"{symbol}: failed to fetch intraday: {e}")

    return symbol

def batch_fetch_intraday_zerodha():
    """
    Batch‐fetch intraday for all tickers & intervals defined in intraday_config.yaml.
    """
    cfg      = load_intraday_config()
    tickers  = cfg.get("underlyings", [])
    zd_cfg   = cfg.get("zerodha", {})
    days     = zd_cfg.get("history_days", 30)
    interval = zd_cfg.get("interval", "5minute")
    end_dt   = datetime.now()
    start_dt = end_dt - timedelta(days=days)
    start    = start_dt.strftime("%Y-%m-%d")
    end      = end_dt.strftime("%Y-%m-%d")

    base       = cfg["output_dir"]
    out_dir    = os.path.join(base, "raw", "zerodha")
    log_path   = os.path.join(base, "logs", "fetch_intraday_zerodha.log")
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    logger = setup_logging("intraday.fetch_zerodha", log_file=log_path)
    logger.info(f"Starting Zerodha intraday fetch: {len(tickers)} symbols, {interval}, {days}d back")

    with ThreadPoolExecutor(max_workers=zd_cfg.get("max_workers", 5)) as exe:
        futures = {
            exe.submit(fetch_one_symbol, sym, start, end, interval, out_dir, logger): sym
            for sym in tickers
        }
        for fut in as_completed(futures):
            sym = futures[fut]
            try:
                fut.result()
            except Exception as e:
                logger.error(f"{sym}: unhandled error: {e}")

if __name__ == "__main__":
    batch_fetch_intraday_zerodha()
