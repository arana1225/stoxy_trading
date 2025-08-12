# File: core/data_utils.py

import os
import pandas as pd

def load_parquet_with_sentiment(cfg: dict, symbol: str) -> pd.DataFrame:
    """
    Given cfg["output_dir"], looks in <output_dir>/features/ for:
      1) {symbol}_with_sentiment.parquet
      2) {symbol}_features.parquet
    and returns the first one found as a DataFrame.
    """
    feats = os.path.join(cfg["output_dir"], "features")
    candidates = [
        os.path.join(feats, f"{symbol}_with_sentiment.parquet"),
        os.path.join(feats, f"{symbol}_features.parquet"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return pd.read_parquet(path)
    raise FileNotFoundError(f"No feature file for '{symbol}' in {feats}")
