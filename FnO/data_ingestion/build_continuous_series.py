# stoxy/fno/data_ingestion/build_continuous_series.py

import os
import glob
import pandas as pd
from core.logging_utils import setup_logging

logger = setup_logging("fno.build_continuous_series")

def build_continuous_ohlcv(contracts_dir: str, underlying: str, save_path: str):
    """
    Stitch all per-contract OHLCV Parquet files for a given underlying
    into one de-duplicated, time-sorted continuous series.

    Args:
        contracts_dir: Directory where raw OHLCV Parquet files live
            (e.g., ".../ohlcv_raw/").
        underlying:   Underlying symbol (e.g., "NIFTY").
        save_path:    Full path to write the continuous Parquet (e.g., ".../continuous/NIFTY_15minute.parquet").

    File Naming Assumption:
        Each raw file under contracts_dir is named as:
          {underlying}_{contract_symbol}_{expiry}_{interval}.parquet
        For example: NIFTY_NIFTY23JUNFUT_2024-06-27_15minute.parquet

    Behavior:
        - Finds all files in contracts_dir matching "{underlying}_*.parquet"
        - Reads them in sorted order (by filename)
        - Concatenates them, sorts by 'date' (or 'timestamp'), tags with 'contract' & 'expiry'
        - Drops duplicate timestamps, keeping the latest (last) row for each timestamp
        - Saves the result as Parquet to save_path
    """
    try:
        # 1) Glob all matching Parquet files for this underlying
        pattern = os.path.join(contracts_dir, f"{underlying}_*.parquet")
        all_files = sorted(glob.glob(pattern))
        if not all_files:
            logger.warning(f"No OHLCV files found for underlying '{underlying}' with pattern: {pattern}")
            return

        # 2) Read & annotate each file, collecting into a list
        df_list = []
        for filepath in all_files:
            try:
                df = pd.read_parquet(filepath)
                # Extract 'contract' and 'expiry' from filename:
                # Filename format: {underlying}_{contract}_{expiry}_{interval}.parquet
                basename = os.path.basename(filepath).replace(".parquet", "")
                parts = basename.split("_")
                # parts = ["NIFTY", "NIFTY23JUNFUT", "2024-06-27", "15minute"]
                if len(parts) >= 4:
                    contract_symbol = parts[1]
                    expiry = parts[2]
                else:
                    contract_symbol = None
                    expiry = None

                # Tag the DataFrame
                df["underlying"] = underlying
                df["contract"] = contract_symbol
                df["expiry"] = expiry

                # Ensure there is a datetime index column named 'date' or 'timestamp'
                if "date" in df.columns:
                    df["date"] = pd.to_datetime(df["date"])
                    df.set_index("date", inplace=True)
                elif "timestamp" in df.columns:
                    df["timestamp"] = pd.to_datetime(df["timestamp"])
                    df.set_index("timestamp", inplace=True)
                else:
                    logger.error(f"No 'date' or 'timestamp' column in {filepath}; cannot set index.")
                    continue

                df_list.append(df)
                logger.debug(f"Loaded {len(df)} rows from {filepath}")
            except Exception as e:
                logger.error(f"Failed to load or parse '{filepath}': {e}")

        if not df_list:
            logger.error(f"After attempting loads, no valid DataFrames for '{underlying}'.")
            return

        # 3) Concatenate & sort
        combined = pd.concat(df_list, axis=0).sort_index()

        # 4) Remove exact-duplicate timestamps, keeping the last occurrence
        before_drop = len(combined)
        combined = combined[~combined.index.duplicated(keep="last")]
        after_drop = len(combined)
        logger.info(
            f"Underlying '{underlying}': concatenated {len(df_list)} files into {before_drop} rows, "
            f"dropped {before_drop - after_drop} duplicate timestamps → {after_drop} rows remain."
        )

        # 5) Reset index to column named 'date' (or 'timestamp'), if desired
        combined = combined.reset_index().rename(columns={"index": "date"})

        # 6) Save to Parquet
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        combined.to_parquet(save_path)
        logger.info(f"Saved continuous series for '{underlying}' to '{save_path}'")
        return combined

    except Exception as e:
        logger.error(f"Error building continuous OHLCV for '{underlying}': {e}")
        return None
