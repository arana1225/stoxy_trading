# File: intraday/features/prepare_intraday_multiwindow_features.py

import os
import glob
import pandas as pd

from core.config import load_intraday_config
from core.logging_utils import setup_logging

def prepare_intraday_multiwindow_features():
    cfg       = load_intraday_config()
    base_dir  = cfg["output_dir"]
    raw_dir   = os.path.join(base_dir, "raw", "zerodha")
    feat_dir  = os.path.join(base_dir, "features")
    os.makedirs(feat_dir, exist_ok=True)

    log_path = os.path.join(base_dir, "logs", "prepare_intraday_multiwindow.log")
    logger   = setup_logging("intraday.multiwindow", log_file=log_path)
    logger.info("Starting multiwindow feature preparation")

    tickers   = cfg.get("underlyings", [])
    intervals = cfg.get("intervals", [])
    if len(intervals) < 2:
        logger.warning("Need at least two intervals for multiwindow features")
        return

    # Lowercase column names in config
    date_col = cfg.get("date_column", "Date").lower()
    ticker_col = cfg.get("ticker_column", "Ticker").lower()

    for symbol in tickers:
        try:
            # Load and suffix each interval's DataFrame
            dfs = []
            for interval in intervals:
                pattern = os.path.join(raw_dir, f"{symbol}_{interval}.parquet")
                files = glob.glob(pattern)
                if not files:
                    logger.warning(f"{symbol}: no file for interval '{interval}'")
                    continue

                # Expect one file
                df = pd.read_parquet(files[0])
                if df.empty:
                    logger.warning(f"{symbol}: empty data for {interval}")
                    continue

                # Normalize to lowercase col names
                df.columns = [c.lower() for c in df.columns]
                # Rename 'date' to 'date_{interval}'
                df = df.rename(columns={date_col: f"{date_col}_{interval}"})
                # Suffix all other cols
                suffix = f"_{interval}"
                df = df.rename(columns={
                    c: f"{c}{suffix}" for c in df.columns
                    if not c.startswith(f"{date_col}_{interval}")
                })
                dfs.append(df)

            if not dfs:
                continue

            # Merge on base interval's date
            df_merged = dfs[0]
            base_date_col = f"{date_col}_{intervals[0]}"
            for df_i in dfs[1:]:
                date_i = [c for c in df_i.columns if c.startswith(f"{date_col}_")][0]
                df_merged = df_merged.merge(
                    df_i,
                    left_on=base_date_col,
                    right_on=date_i,
                    how="left"
                )

            # Forward‐fill missing values from higher‐timeframe merges
            df_merged.fillna(method="ffill", inplace=True)

            # Compute next‐interval targets based on base close
            close_col = f"close_{intervals[0]}"
            df_merged["next_close"]     = df_merged[close_col].shift(-1)
            df_merged["next_direction"] = (df_merged["next_close"] > df_merged[close_col]).astype(int)
            df_merged["next_return"]    = (df_merged["next_close"] - df_merged[close_col]) / df_merged[close_col]

            # Drop rows with NA (from shift)
            df_merged.dropna(inplace=True)
            df_merged.reset_index(drop=True, inplace=True)

            out_path = os.path.join(feat_dir, f"{symbol}_multiwindow_features.parquet")
            df_merged.to_parquet(out_path, index=False)
            logger.info(f"{symbol}: multiwindow features saved → {out_path}")

        except Exception as e:
            logger.error(f"{symbol}: error in multiwindow feature prep: {e}")

if __name__ == "__main__":
    prepare_intraday_multiwindow_features()
