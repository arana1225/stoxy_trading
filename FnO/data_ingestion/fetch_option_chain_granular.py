# File: stoxy-model-training/fno/data_ingestion/fetch_option_chain_granular.py

import os
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.config import load_fno_config
from core.logging_utils import setup_logging
from core.zerodha_client import get_kite_client

logger = setup_logging("fno.fetch_option_chain_granular")

def fetch_and_save_chain(symbol: str, expiry: str, out_dir: str):
    """
    Fetch the full option chain for a given symbol & expiry,
    then save each strike row in one Parquet file for granular analysis.
    """
    try:
        kite = get_kite_client()
        chain = kite.oi_chain(symbol, expiry=expiry)
        if not chain:
            logger.warning(f"{symbol} @ {expiry}: no option chain returned")
            return

        df = pd.DataFrame(chain)
        # ensure expiry column
        df["expiry"] = expiry
        df["symbol"] = symbol

        # write one file containing the entire chain for this expiry
        fname = f"{symbol}_{expiry}.parquet"
        path = os.path.join(out_dir, fname)
        df.to_parquet(path, index=False)
        logger.info(f"Saved granular option chain → {path}")

    except Exception as e:
        logger.error(f"{symbol} @ {expiry}: failed to fetch granular chain: {e}")

def batch_fetch_option_chain_granular():
    """
    Batch‐fetch option chains for each symbol and expiry listed in fno_config.yaml.
    Writes one Parquet per (symbol, expiry) under <output_dir>/option_chain_granular/.
    """
    cfg       = load_fno_config()
    symbols   = cfg.get("symbols", [])
    expiries  = cfg.get("expiries", [])
    base_dir  = cfg.get("output_dir", "./fno_data")
    out_dir   = os.path.join(base_dir, "option_chain_granular")
    os.makedirs(out_dir, exist_ok=True)

    max_workers = cfg.get("data_ingestion", {}).get("max_workers", 5)

    logger.info(f"Starting granular fetch for symbols {symbols} and expiries {expiries}")
    with ThreadPoolExecutor(max_workers=max_workers) as exe:
        futures = {
            exe.submit(fetch_and_save_chain, sym, exp, out_dir): (sym, exp)
            for sym in symbols
            for exp in expiries
        }
        for fut in as_completed(futures):
            sym, exp = futures[fut]
            try:
                fut.result()
            except Exception as e:
                logger.error(f"{sym} @ {exp}: unhandled error: {e}")

if __name__ == "__main__":
    batch_fetch_option_chain_granular()
