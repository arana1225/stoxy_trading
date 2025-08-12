# stocks/features/build_macro_features.py

import os
import pandas as pd

from core.config       import load_stocks_config
from core.logging_utils import setup_logging

def build_macro_features():
    # Load your stocks-specific config (stocks_config.yaml)
    cfg         = load_stocks_config()
    base_dir    = cfg.get("output_dir", "stocks/outputs")
    macro_cfg   = cfg.get("macro", {})
    indicators  = macro_cfg.get("indicators", {})
    date_col    = cfg.get("date_column", "Date")

    # Input & output directories (overrideable in config)
    macro_dir   = macro_cfg.get("input_dir",  os.path.join(base_dir, "macro"))
    feat_dir    = cfg.get("features_dir",     os.path.join(base_dir, "features"))
    os.makedirs(feat_dir, exist_ok=True)

    # Logger
    logger = setup_logging("stocks.build_macro_features")
    logger.info("Starting macro feature build")

    if not indicators:
        logger.warning("No macro.indicators configured; skipping")
        return

    dfs = []
    for name in indicators:
        fname = f"{name.lower()}.parquet"
        fpath = os.path.join(macro_dir, fname)
        if not os.path.exists(fpath):
            logger.warning(f"Missing macro file for '{name}': {fpath}")
            continue

        try:
            df = pd.read_parquet(fpath)
            # Ensure we have a date column
            if date_col not in df.columns:
                df = df.rename(columns={df.columns[0]: date_col})
            df[date_col] = pd.to_datetime(df[date_col])

            # Pick the single value column (everything except date)
            val_cols = [c for c in df.columns if c != date_col]
            if not val_cols:
                logger.error(f"No value column found in {fpath}; skipping")
                continue

            df = df[[date_col, val_cols[0]]].rename(columns={val_cols[0]: name})
            dfs.append(df)
            logger.info(f"Loaded '{name}' from {fpath}")

        except Exception as e:
            logger.error(f"Error loading '{name}' from {fpath}: {e}")

    if not dfs:
        logger.error("No macro data loaded; aborting.")
        return

    # Merge all indicators on date
    macro_df = dfs[0]
    for df in dfs[1:]:
        macro_df = macro_df.merge(df, on=date_col, how="outer")

    macro_df = macro_df.sort_values(date_col).reset_index(drop=True)

    # Fill small gaps if configured
    fill_method = macro_cfg.get("fill_method")
    if fill_method == 'ffill':
     macro_df.ffill(inplace=True)
    elif fill_method == 'bfill':
     macro_df.bfill(inplace=True)
    else:
     macro_df.fillna(fill_method, inplace=True)

    # Write out the combined macro features
    out_path = os.path.join(feat_dir, "macro_features.parquet")
    try:
        macro_df.to_parquet(out_path, index=False)
        logger.info(f"Saved macro features → {out_path}")
    except Exception as e:
        logger.error(f"Failed to save macro features to {out_path}: {e}")

if __name__ == "__main__":
    build_macro_features()
