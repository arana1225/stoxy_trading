import os
import pandas as pd
import pickle
from core.logging_utils import setup_logging

logger = setup_logging("core.macro_fetcher")

# Directory for local cache of macro data (for your own cache, not wbdata)
CACHE_DIR = os.path.join(os.getcwd(), "macro_cache")
os.makedirs(CACHE_DIR, exist_ok=True)

def _cache_path(indicator):
    return os.path.join(CACHE_DIR, f"{indicator}_cache.pkl")

def fetch_macro_data(indicator, start_date=None, end_date=None, force_refresh=False):
    """
    Fetch macro data for India using World Bank, with only in-memory wbdata cache.
    Only data within [start_date, end_date] will be returned.
    """
    # Use your own cache for quick reloads (optional)
    cache_file = _cache_path(indicator)
    if os.path.exists(cache_file) and not force_refresh:
        try:
            with open(cache_file, "rb") as f:
                df = pickle.load(f)
                logger.info(f"Loaded {indicator} from cache.")
                if start_date and end_date:
                    df = df[(df.index >= start_date) & (df.index <= end_date)]
                return df
        except Exception as e:
            logger.warning(f"Cache load failed for {indicator}: {e}")

    # Use only in-memory wbdata cache!
    try:
        os.environ['WBDATA_CACHE'] = "memory"  # Set env BEFORE import
        from wbdata import Client              # Import only inside function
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
            with open(cache_file, "wb") as f:
                pickle.dump(df, f)
            return df
        else:
            logger.warning(f"Indicator {indicator} not mapped for World Bank.")
    except Exception as e:
        logger.error(f"World Bank fetch failed for {indicator}: {e}")

    logger.error(f"Unable to fetch macro data for {indicator} (World Bank failed).")
    return pd.DataFrame()
