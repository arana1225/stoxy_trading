import os
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.collect_macro")

CACHE_DIR = os.path.join(os.path.dirname(__file__), ".macro_cache")
os.makedirs(CACHE_DIR, exist_ok=True)

def _cache_path(indicator, start_date, end_date):
    sd = pd.to_datetime(start_date).strftime("%Y%m%d") if start_date else "start"
    ed = pd.to_datetime(end_date).strftime("%Y%m%d") if end_date else "end"
    fname = f"{indicator.lower()}_{sd}_{ed}.parquet"
    return os.path.join(CACHE_DIR, fname)

def fetch_macro_data(indicator, start_date=None, end_date=None, force_refresh=False):
    """
    Fetch macro data for India using World Bank, with persistent cache.
    Only data within [start_date, end_date] will be returned.
    """
    cache_path = _cache_path(indicator, start_date, end_date)
    if not force_refresh and os.path.exists(cache_path):
        try:
            df = pd.read_parquet(cache_path)
            logger.info(f"Loaded {indicator} from cache: {cache_path}")
            return df
        except Exception as e:
            logger.warning(f"Cache load failed for {indicator}: {e}")

    try:
        from wbdata import Client  # Only import here!
        indicators = {
            "GDP": "NY.GDP.MKTP.CD",
            "CPI": "FP.CPI.TOTL",
            "UNEMPLOYMENT": "SL.UEM.TOTL.ZS",
        }
        code = indicators.get(indicator)
        if code:
            client = Client(cache="memory")
            df = client.get_dataframe({code: indicator}, country="IN")
            if start_date and end_date:
                df = df[(df.index >= start_date) & (df.index <= end_date)]
            logger.info(f"Fetched {indicator} from World Bank.")
            try:
                df.to_parquet(cache_path, index=True)
                logger.info(f"Saved {indicator} to cache: {cache_path}")
            except Exception as e:
                logger.warning(f"Cache save failed for {indicator}: {e}")
            return df
        else:
            logger.warning(f"Indicator {indicator} not mapped for World Bank.")
    except Exception as e:
        logger.error(f"World Bank fetch failed for {indicator}: {e}")

    logger.error(f"Unable to fetch macro data for {indicator} (World Bank failed).")
    return pd.DataFrame()

def fetch_and_save_indicator(name: str, output_dir: str, start_date, end_date):
    try:
        df = fetch_macro_data(name, start_date, end_date)
        if df is not None and not df.empty:
            if isinstance(df.index, pd.MultiIndex) or not isinstance(df.index, pd.RangeIndex):
                df = df.reset_index()
            path = os.path.join(output_dir, f"{name.lower()}.parquet")
            df.to_parquet(path, index=False)
            logger.info(f"{name}: saved macro data → {path}")
        else:
            logger.error(f"{name}: macro fetch returned no data")
    except Exception as e:
        logger.error(f"{name}: macro fetch error: {e}")

def batch_fetch_macro(start_date, end_date):
    cfg = load_stocks_config()
    indicators = cfg.get("macro", {}).get("indicators", {})
    max_workers = cfg.get("macro", {}).get("max_workers", 3)
    base_dir    = cfg["output_dir"]
    out_dir     = os.path.join(base_dir, "macro")
    os.makedirs(out_dir, exist_ok=True)

    logger.info(f"Starting macro fetch for indicators: {list(indicators.keys())}")
    with ThreadPoolExecutor(max_workers=max_workers) as exe:
        futures = {
            exe.submit(fetch_and_save_indicator, name, out_dir, start_date, end_date): name
            for name in indicators.keys()
        }
        for fut in as_completed(futures):
            name = futures[fut]
            try:
                fut.result()
            except Exception as e:
                logger.error(f"Unhandled error for {name}: {e}")

if __name__ == "__main__":
    cfg = load_stocks_config()
    date_cfg = cfg.get('date_range', {})
    start_date = pd.to_datetime(date_cfg.get("from", "2021-01-01"))
    end_date = pd.to_datetime(date_cfg.get("to", datetime.datetime.now().strftime('%Y-%m-%d')))
    batch_fetch_macro(start_date, end_date)
