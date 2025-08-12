import os

import pandas as pd
from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.features.insider_transactions")

def build_insider_features():
    cfg = load_stocks_config()
    tickers = cfg["underlyings"]

    base_dir = cfg["output_dir"]
    insider_dir = os.path.join(base_dir, "insider_transactions")
    features_dir = os.path.join(base_dir, "features")

    for ticker in tickers:
        ohlcv_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        insider_path = os.path.join(insider_dir, f"{ticker}_insider.parquet")

        if not os.path.exists(ohlcv_path):
            logger.warning(f"{ticker}: OHLCV features missing, skipping.")
            continue

        ohlcv_df = pd.read_parquet(ohlcv_path)
        ohlcv_df["date"] = pd.to_datetime(ohlcv_df["date"]).dt.date

        if os.path.exists(insider_path):
            insider_df = pd.read_parquet(insider_path)
            insider_df["transactionDate"] = pd.to_datetime(insider_df["transactionDate"]).dt.date
            insider_agg = insider_df.groupby("transactionDate").agg({
                "change": "sum",
                "transactionPrice": "mean"
            }).rename(columns={
                "change": "insider_net_shares",
                "transactionPrice": "avg_insider_price"
            }).reset_index().rename(columns={"transactionDate": "date"})

            ohlcv_df = ohlcv_df.merge(insider_agg, on="date", how="left")
            ohlcv_df["insider_net_shares"] = ohlcv_df["insider_net_shares"].fillna(0)
            ohlcv_df["avg_insider_price"] = ohlcv_df["avg_insider_price"].fillna(method='ffill').fillna(0)
        else:
            ohlcv_df["insider_net_shares"] = 0
            ohlcv_df["avg_insider_price"] = 0

        ohlcv_df.to_parquet(ohlcv_path, index=False)
        logger.info(f"{ticker}: insider transactions merged into features.")

if __name__ == "__main__":
    build_insider_features()
