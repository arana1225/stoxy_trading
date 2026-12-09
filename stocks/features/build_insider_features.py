import os

import numpy as np
import pandas as pd
from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging

logger = setup_logging("stocks.features.insider_transactions")
REQUIRED_INSIDER_COLUMNS = {"transactionDate", "change", "transactionPrice"}


def _normalize_date_series(series: pd.Series) -> pd.Series:
    series = pd.to_datetime(series, errors="coerce")
    tz = getattr(series.dt, "tz", None)
    if tz is not None:
        series = series.dt.tz_convert(None)
    series = series.dt.normalize()
    return series.astype("datetime64[ns]")


def _days_since_event(flag_series: pd.Series) -> pd.Series:
    flags = flag_series.fillna(0).astype(int).to_numpy()
    result = []
    last_seen = None
    for index, flag in enumerate(flags):
        if flag > 0:
            last_seen = index
            result.append(0.0)
        elif last_seen is None:
            result.append(np.nan)
        else:
            result.append(float(index - last_seen))
    return pd.Series(result, index=flag_series.index, dtype="float64")


def build_insider_features():
    cfg = load_stocks_config()
    tickers = get_universe(cfg)

    base_dir = cfg["output_dir"]
    insider_dir = os.path.join(base_dir, "insider_transactions")
    features_dir = os.path.join(base_dir, "features")

    for ticker in tickers:
        ohlcv_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        insider_path = os.path.join(insider_dir, f"{ticker}_insiders.parquet")

        if not os.path.exists(ohlcv_path):
            logger.warning(f"{ticker}: OHLCV features missing, skipping.")
            continue

        ohlcv_df = pd.read_parquet(ohlcv_path)
        ohlcv_df["date"] = _normalize_date_series(ohlcv_df["date"])
        ohlcv_df = ohlcv_df.dropna(subset=["date"]).sort_values("date")

        if os.path.exists(insider_path):
            insider_df = pd.read_parquet(insider_path)
            if REQUIRED_INSIDER_COLUMNS.issubset(insider_df.columns):
                insider_df["transactionDate"] = _normalize_date_series(
                    insider_df["transactionDate"]
                )
                insider_df = insider_df.dropna(subset=["transactionDate"])
                insider_agg = insider_df.groupby("transactionDate").agg({
                    "change": "sum",
                    "transactionPrice": "mean"
                }).rename(columns={
                    "change": "insider_net_shares",
                    "transactionPrice": "avg_insider_price"
                }).reset_index().rename(columns={"transactionDate": "date"})

                ohlcv_df = ohlcv_df.merge(insider_agg, on="date", how="left")
                ohlcv_df["insider_net_shares"] = ohlcv_df["insider_net_shares"].fillna(
                    0)
                ohlcv_df["avg_insider_price"] = ohlcv_df["avg_insider_price"].ffill().fillna(
                    0)
            else:
                logger.warning(
                    "%s: insider file missing required columns, defaulting insider features to zero.",
                    ticker,
                )
                ohlcv_df["insider_net_shares"] = 0
                ohlcv_df["avg_insider_price"] = 0
        else:
            ohlcv_df["insider_net_shares"] = 0
            ohlcv_df["avg_insider_price"] = 0

        ohlcv_df["insider_event_flag"] = (
            ohlcv_df["insider_net_shares"] != 0).astype(float)
        ohlcv_df["days_since_insider"] = _days_since_event(
            ohlcv_df["insider_event_flag"])
        ohlcv_df["insider_feature_coverage"] = ohlcv_df[
            ["insider_net_shares", "avg_insider_price", "insider_event_flag"]
        ].notna().mean(axis=1)

        ohlcv_df.to_parquet(ohlcv_path, index=False)
        logger.info(f"{ticker}: insider transactions merged into features.")


if __name__ == "__main__":
    build_insider_features()
