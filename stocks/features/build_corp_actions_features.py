import os
import pandas as pd
from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.features.corporate_actions")

def build_corp_actions_features():
    cfg = load_stocks_config()
    tickers = cfg["underlyings"]

    base_dir = cfg["output_dir"]
    div_dir = os.path.join(base_dir, "corporate_actions", "dividends")
    split_dir = os.path.join(base_dir, "corporate_actions", "splits")
    features_dir = os.path.join(base_dir, "features")

    for ticker in tickers:
        ohlcv_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        if not os.path.exists(ohlcv_path):
            logger.warning(f"{ticker}: OHLCV features missing, skipping.")
            continue

        ohlcv_df = pd.read_parquet(ohlcv_path)

        # Add Dividends
        div_path = os.path.join(div_dir, f"{ticker}_dividends.parquet")
        if os.path.exists(div_path):
            div_df = pd.read_parquet(div_path)[["date", "amount"]]
            div_df["date"] = pd.to_datetime(div_df["date"]).dt.date
            ohlcv_df["date"] = pd.to_datetime(ohlcv_df["date"]).dt.date
            ohlcv_df = ohlcv_df.merge(div_df, on="date", how="left")
            ohlcv_df["dividend_amount"] = ohlcv_df["amount"].fillna(0)
            ohlcv_df.drop("amount", axis=1, inplace=True)
        else:
            ohlcv_df["dividend_amount"] = 0

        # Add Splits
        split_path = os.path.join(split_dir, f"{ticker}_splits.parquet")
        if os.path.exists(split_path):
            split_df = pd.read_parquet(split_path)[["date", "ratio"]]
            split_df["date"] = pd.to_datetime(split_df["date"]).dt.date
            ohlcv_df = ohlcv_df.merge(split_df, on="date", how="left")
            ohlcv_df["split_ratio"] = ohlcv_df["ratio"].fillna(1)
            ohlcv_df.drop("ratio", axis=1, inplace=True)
        else:
            ohlcv_df["split_ratio"] = 1

        ohlcv_df.to_parquet(ohlcv_path, index=False)
        logger.info(f"{ticker}: corporate actions merged into features.")

if __name__ == "__main__":
    build_corp_actions_features()
