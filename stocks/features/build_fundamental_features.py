import os
import pandas as pd
from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.features.fundamentals")

def build_fundamental_features():
    cfg = load_stocks_config()
    tickers = cfg["underlyings"]

    base_dir = cfg["output_dir"]
    fund_dir = os.path.join(base_dir, "fundamentals")
    features_dir = os.path.join(base_dir, "features")

    for ticker in tickers:
        ohlcv_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        fund_path = os.path.join(fund_dir, f"{ticker}_fundamentals.parquet")

        if not os.path.exists(ohlcv_path) or not os.path.exists(fund_path):
            logger.warning(f"{ticker}: missing OHLCV or fundamentals, skipping.")
            continue

        ohlcv_df = pd.read_parquet(ohlcv_path)
        fund_df = pd.read_parquet(fund_path).iloc[0]

        # Append fundamentals as static columns
        merged_df = pd.concat([ohlcv_df, fund_df], axis=1)

        ohlcv_df.to_parquet(ohlcv_path, index=False)
        logger.info(f"{ticker}: fundamentals merged into features.")

if __name__ == "__main__":
    build_fundamental_features()
