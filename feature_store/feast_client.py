#!/usr/bin/env python3
# File: feature_store/feast_client.py

import os
import logging

from core.config     import load_stocks_config
from core.data_utils import load_parquet_with_sentiment

logger = logging.getLogger(__name__)
REPO_PATH = os.path.dirname(__file__)  # points at feature_store/feature_store.yaml

# Try to import Feast; if missing, fall back to local parquet
try:
    from feast import FeatureStore
except ImportError:
    FeatureStore = None


def fetch_stock_features(symbol: str):
    """
    Return a DataFrame of features for `symbol`:
      - If Feast is installed and config is valid, fetch from the online store.
      - Otherwise, fall back to reading local parquet (with sentiment).
    """
    cfg = load_stocks_config()

    # No Feast SDK → use local parquet
    if FeatureStore is None:
        logger.warning("Feast SDK not installed—using local parquet fallback")
        return load_parquet_with_sentiment(cfg, symbol)

    # Try initializing Feast against your feature_store/ directory
    try:
        fs = FeatureStore(repo_path=REPO_PATH)
    except Exception as e:
        logger.error(f"Failed to load Feast repo at {REPO_PATH}: {e}", exc_info=True)
        logger.warning("Falling back to local parquet features")
        return load_parquet_with_sentiment(cfg, symbol)

    # Fetch online features by entity (ticker) and feature refs
    try:
        df = fs.get_online_features(
            entity_rows=[{"ticker": symbol}],
            features=[
                "ohlcv_features:close",
                "ohlcv_features:macd",
                # add more feature refs as needed...
            ]
        ).to_df()
        return df

    except Exception as e:
        logger.error(f"Error fetching online features for {symbol}: {e}", exc_info=True)
        logger.warning("Falling back to local parquet features")
        return load_parquet_with_sentiment(cfg, symbol)
