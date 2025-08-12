#!/usr/bin/env python3
# File: stocks/data_ingestion/fetch_stocks_ohlcv.py

import os
from dotenv import load_dotenv, find_dotenv

import logging
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

from core.config import load_stocks_config
from core.zerodha_client import get_kite_client

logger = logging.getLogger("stocks.fetch_ohlcv")

def fetch_and_save(
    client,
    symbol: str,
    instrument_token: int,
    start_date: str,
    end_date: str,
    output_dir: str,
    interval: str = "day"
):
    """
    Fetch OHLCV data for one symbol via Zerodha KiteConnect client
    and save as Parquet.
    """
    try:
        # Fetch historical data (returns list of dicts)
        data = client.historical_data(
            instrument_token=instrument_token,
            from_date=start_date,
            to_date=end_date,
            interval=interval,
            continuous=False
        )
        if not data:
            logger.warning(f"No data fetched for {symbol} ({start_date}–{end_date})")
            return

        df = pd.DataFrame(data)
        # Rename date column if present
        if 'date' in df.columns:
            df = df.rename(columns={'date': 'Date'})
        df['Ticker'] = symbol

        os.makedirs(output_dir, exist_ok=True)
        filepath = os.path.join(output_dir, f"{symbol}_ohlcv.parquet")
        df.to_parquet(filepath, index=False)
        logger.info(f"Saved OHLCV for {symbol} → {filepath}")

    except Exception as e:
        logger.error(f"Error fetching {symbol}: {e}", exc_info=True)


def batch_fetch_ohlcv():
    """
    Batch-fetch OHLCV for all configured symbols and save them.

    Reads `underlyings`, `instrument_tokens`, `history_days`, `interval` from config.
    """
    # Always load .env at start
    load_dotenv(find_dotenv())
    cfg = load_stocks_config()
    tickers = cfg.get('underlyings', [])
    from core.zerodha_utils import get_instrument_tokens_map
    tokens_map = get_instrument_tokens_map(tickers)

    if not tickers or not tokens_map:
        logger.error("No tickers or instrument tokens configured for OHLCV fetch")
        return

    # Only one client per run
    client = get_kite_client()

    days = cfg.get('history_days', 365 * 5)
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=days)
    start_str = start_dt.strftime('%Y-%m-%d')
    end_str = end_dt.strftime('%Y-%m-%d')

    base_dir = cfg['output_dir']
    ohlcv_dir = os.path.join(base_dir, 'ohlcv_raw')
    os.makedirs(ohlcv_dir, exist_ok=True)

    max_workers = cfg.get('fetch_max_workers', 5)
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                fetch_and_save,
                client,
                symbol,
                tokens_map[symbol],
                start_str,
                end_str,
                ohlcv_dir,
                cfg.get('interval', 'day')
            ): symbol
            for symbol in tickers
        }
        for future in as_completed(futures):
            sym = futures[future]
            try:
                future.result()
            except Exception as e:
                logger.error(f"Unhandled error fetching {sym}: {e}", exc_info=True)

if __name__ == '__main__':
    batch_fetch_ohlcv()
