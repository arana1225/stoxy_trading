# stocks/features/build_macro_features.py
"""
Macro Feature Builder
---------------------
Merges macro indicators (GDP, CPI, unemployment), FII/DII daily flows, and
global macro (USD/INR, NASDAQ) into per-symbol feature parquets.

FII/DII features are applied with a 1-day lag to avoid lookahead:
  macro_fii_net_buy_cr      — FII net buy/sell (crore INR, t-1)
  macro_dii_net_buy_cr      — DII net buy/sell (crore INR, t-1)
  macro_fii_dii_combined_cr — FII+DII combined net (crore INR, t-1)
  macro_fii_gross_buy_cr    — FII gross buy (crore INR, t-1)
  macro_fii_gross_sell_cr   — FII gross sell (crore INR, t-1)
  macro_dii_gross_buy_cr    — DII gross buy (crore INR, t-1)
  macro_dii_gross_sell_cr   — DII gross sell (crore INR, t-1)
  macro_fii_buy_sell_ratio  — FII gross_buy / gross_sell (t-1); 0 when sell=0
  macro_fiidii_pressure     — sign(fii+dii combined): 1=net buy, -1=net sell, 0=neutral

Global macro features are applied with a 1-day lag to avoid lookahead:
  macro_global_usdinr_close     — USD/INR closing rate (t-1)
  macro_global_usdinr_1d_return — 1-day log return of USD/INR (t-1)
  macro_global_usdinr_5d_return — 5-day log return of USD/INR (t-1)
  macro_global_nasdaq_close     — NASDAQ Composite close (t-1)
  macro_global_nasdaq_1d_return — 1-day log return of NASDAQ (t-1)
  macro_global_nasdaq_5d_return — 5-day log return of NASDAQ (t-1)

GDP/CPI/unemployment are forward-filled (low-frequency; no lookahead risk at
daily granularity since they are published with a reporting lag).
"""

import os
import numpy as np
import pandas as pd

from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging

_FII_DII_FILENAME    = "fii_dii_flows.parquet"
_GLOBAL_MACRO_FILENAME = "global_macro.parquet"

# Columns we read from global_macro.parquet and how they land in feature frames
_GLOBAL_MACRO_COLS = [
    "date",
    "usdinr_close",
    "usdinr_1d_return",
    "usdinr_5d_return",
    "nasdaq_close",
    "nasdaq_1d_return",
    "nasdaq_5d_return",
]

_GLOBAL_MACRO_RENAME = {
    "usdinr_close":        "macro_global_usdinr_close",
    "usdinr_1d_return":    "macro_global_usdinr_1d_return",
    "usdinr_5d_return":    "macro_global_usdinr_5d_return",
    "nasdaq_close":        "macro_global_nasdaq_close",
    "nasdaq_1d_return":    "macro_global_nasdaq_1d_return",
    "nasdaq_5d_return":    "macro_global_nasdaq_5d_return",
}

GLOBAL_MACRO_FEATURE_COLUMNS = list(_GLOBAL_MACRO_RENAME.values())

# Columns we read from the FII/DII parquet
_FII_DII_COLS = [
    "date",
    "fii_net_buy_cr",
    "dii_net_buy_cr",
    "fii_dii_combined_net_cr",
    "fii_gross_buy_cr",
    "fii_gross_sell_cr",
    "dii_gross_buy_cr",
    "dii_gross_sell_cr",
]

# How they get renamed in feature frames
_FII_DII_RENAME = {
    "fii_net_buy_cr":         "macro_fii_net_buy_cr",
    "dii_net_buy_cr":         "macro_dii_net_buy_cr",
    "fii_dii_combined_net_cr":"macro_fii_dii_combined_cr",
    "fii_gross_buy_cr":       "macro_fii_gross_buy_cr",
    "fii_gross_sell_cr":      "macro_fii_gross_sell_cr",
    "dii_gross_buy_cr":       "macro_dii_gross_buy_cr",
    "dii_gross_sell_cr":      "macro_dii_gross_sell_cr",
}

# All macro_fii/dii column names that land in feature files
FII_DII_FEATURE_COLUMNS = list(_FII_DII_RENAME.values()) + [
    "macro_fii_buy_sell_ratio",
    "macro_fiidii_pressure",
]


def _load_fii_dii(macro_dir: str, logger) -> pd.DataFrame:
    """
    Load FII/DII flows, apply 1-day lag, rename columns, add derived features.
    Returns a DataFrame indexed/sorted on date, or an empty DataFrame on failure.
    """
    path = os.path.join(macro_dir, _FII_DII_FILENAME)
    if not os.path.exists(path):
        logger.warning("[MACRO-FII] fii_dii_flows.parquet not found at %s — FII/DII features will be NaN", path)
        return pd.DataFrame()

    try:
        df = pd.read_parquet(path)
    except Exception as exc:
        logger.warning("[MACRO-FII] failed to read %s: %s", path, exc)
        return pd.DataFrame()

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)

    # Keep only the columns we care about (others like source/fetched_at are not features)
    present = [c for c in _FII_DII_COLS if c in df.columns]
    df = df[present].copy()

    # Rename to macro_* prefix
    df = df.rename(columns={k: v for k, v in _FII_DII_RENAME.items() if k in df.columns})

    # Derived features
    buy_col  = "macro_fii_gross_buy_cr"
    sell_col = "macro_fii_gross_sell_cr"
    comb_col = "macro_fii_dii_combined_cr"

    if buy_col in df.columns and sell_col in df.columns:
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(
                df[sell_col].fillna(0) != 0,
                df[buy_col].fillna(0) / df[sell_col].fillna(0),
                0.0,
            )
        df["macro_fii_buy_sell_ratio"] = ratio.astype(float)
    else:
        df["macro_fii_buy_sell_ratio"] = np.nan

    if comb_col in df.columns:
        df["macro_fiidii_pressure"] = np.sign(df[comb_col].fillna(0)).astype(float)
    else:
        df["macro_fiidii_pressure"] = np.nan

    # 1-day lag: shift numeric macro columns by 1 so today's feature = yesterday's flow
    lag_cols = [c for c in df.columns if c != "date"]
    df[lag_cols] = df[lag_cols].shift(1)

    logger.info("[MACRO-FII] loaded %d FII/DII flow rows (1-day lag applied)", len(df))
    return df


def _merge_fii_dii_into_symbol(features_df: pd.DataFrame, fii_dii_df: pd.DataFrame) -> pd.DataFrame:
    """
    Left-join FII/DII features onto symbol feature frame by date.
    Fills remaining NaN with 0 for flow columns (conservative: no flow = 0 pressure).
    """
    if fii_dii_df.empty:
        for col in FII_DII_FEATURE_COLUMNS:
            if col not in features_df.columns:
                features_df[col] = np.nan
        return features_df

    merged = pd.merge_asof(
        features_df.sort_values("date"),
        fii_dii_df.sort_values("date"),
        on="date",
        direction="backward",
    )
    # Zero-fill the flow columns: missing = no institutional data available → neutral
    for col in FII_DII_FEATURE_COLUMNS:
        if col not in merged.columns:
            merged[col] = np.nan
        else:
            merged[col] = merged[col].fillna(0.0)

    return merged


def _load_global_macro(macro_dir: str, logger) -> pd.DataFrame:
    """
    Load global macro (USD/INR, NASDAQ), apply 1-day lag, rename columns.
    Returns a DataFrame sorted on date, or an empty DataFrame on failure.
    """
    path = os.path.join(macro_dir, _GLOBAL_MACRO_FILENAME)
    if not os.path.exists(path):
        logger.warning(
            "[MACRO-GLOBAL] global_macro.parquet not found at %s — "
            "USD/INR + NASDAQ features will be NaN", path,
        )
        return pd.DataFrame()

    try:
        df = pd.read_parquet(path)
    except Exception as exc:
        logger.warning("[MACRO-GLOBAL] failed to read %s: %s", path, exc)
        return pd.DataFrame()

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)

    present = [c for c in _GLOBAL_MACRO_COLS if c in df.columns]
    df = df[present].copy()

    df = df.rename(columns={k: v for k, v in _GLOBAL_MACRO_RENAME.items() if k in df.columns})

    # 1-day lag: shift numeric columns so today's feature = yesterday's global price
    lag_cols = [c for c in df.columns if c != "date"]
    df[lag_cols] = df[lag_cols].shift(1)

    logger.info("[MACRO-GLOBAL] loaded %d global macro rows (1-day lag applied)", len(df))
    return df


def _merge_global_macro_into_symbol(features_df: pd.DataFrame, global_df: pd.DataFrame) -> pd.DataFrame:
    """
    Left-join global macro features onto symbol feature frame by date (backward fill).
    """
    if global_df.empty:
        for col in GLOBAL_MACRO_FEATURE_COLUMNS:
            if col not in features_df.columns:
                features_df[col] = np.nan
        return features_df

    merged = pd.merge_asof(
        features_df.sort_values("date"),
        global_df.sort_values("date"),
        on="date",
        direction="backward",
    )

    for col in GLOBAL_MACRO_FEATURE_COLUMNS:
        if col not in merged.columns:
            merged[col] = np.nan

    return merged


def build_macro_features(cfg: dict = None) -> None:
    cfg       = cfg or load_stocks_config()
    base_dir  = cfg.get("output_dir", "stocks/outputs")
    macro_cfg = cfg.get("macro", {})
    indicators = macro_cfg.get("indicators", {})
    date_col  = cfg.get("date_column", "date")

    macro_dir = macro_cfg.get("input_dir",  os.path.join(base_dir, "macro"))
    feat_dir  = cfg.get("features_dir",     os.path.join(base_dir, "features"))
    os.makedirs(feat_dir, exist_ok=True)

    logger = setup_logging("stocks.build_macro_features")
    logger.info("Starting macro feature build (GDP/CPI/unemployment + FII/DII)")

    # ------------------------------------------------------------------
    # 1. Build combined low-frequency macro frame (GDP, CPI, unemployment)
    # ------------------------------------------------------------------
    low_freq_dfs = []
    for name in (indicators or {}):
        fname = f"{name.lower()}.parquet"
        fpath = os.path.join(macro_dir, fname)
        if not os.path.exists(fpath):
            logger.warning("Missing macro file for '%s': %s", name, fpath)
            continue
        try:
            df = pd.read_parquet(fpath)
            if date_col not in df.columns:
                df = df.rename(columns={df.columns[0]: date_col})
            df[date_col] = pd.to_datetime(df[date_col])
            val_cols = [c for c in df.columns if c != date_col]
            if not val_cols:
                logger.error("No value column in %s; skipping", fpath)
                continue
            df = df[[date_col, val_cols[0]]].rename(columns={val_cols[0]: name})
            low_freq_dfs.append(df)
            logger.info("Loaded '%s' from %s", name, fpath)
        except Exception as exc:
            logger.error("Error loading '%s' from %s: %s", name, fpath, exc)

    # ------------------------------------------------------------------
    # 2. Load FII/DII (daily, 1-day lag already applied)
    # ------------------------------------------------------------------
    fii_dii_df = _load_fii_dii(macro_dir, logger)

    # ------------------------------------------------------------------
    # 2b. Load global macro — USD/INR + NASDAQ (1-day lag applied)
    # ------------------------------------------------------------------
    global_macro_df = _load_global_macro(macro_dir, logger)

    # ------------------------------------------------------------------
    # 3. Write combined low-frequency macro_features.parquet (unchanged behaviour)
    # ------------------------------------------------------------------
    if low_freq_dfs:
        macro_df = low_freq_dfs[0]
        for df in low_freq_dfs[1:]:
            macro_df = macro_df.merge(df, on=date_col, how="outer")
        macro_df = macro_df.sort_values(date_col).reset_index(drop=True)

        fill_method = macro_cfg.get("fill_method")
        if fill_method == "ffill":
            macro_df.ffill(inplace=True)
        elif fill_method == "bfill":
            macro_df.bfill(inplace=True)
        else:
            macro_df.fillna(fill_method, inplace=True)

        out_path = os.path.join(feat_dir, "macro_features.parquet")
        try:
            macro_df.to_parquet(out_path, index=False)
            logger.info("Saved combined macro features → %s", out_path)
        except Exception as exc:
            logger.error("Failed to save macro features: %s", exc)
    else:
        logger.warning("No low-frequency macro data loaded; skipping macro_features.parquet")

    # ------------------------------------------------------------------
    # 4. Merge FII/DII + global macro into every symbol feature parquet
    # ------------------------------------------------------------------
    has_fiidii = not fii_dii_df.empty
    has_global = not global_macro_df.empty

    if not has_fiidii:
        logger.warning("[MACRO-FII] No FII/DII data — FII/DII columns will be NaN")
    if not has_global:
        logger.warning("[MACRO-GLOBAL] No global macro data — USD/INR + NASDAQ columns will be NaN")

    tickers = get_universe(cfg)
    ok, skipped, failed = 0, 0, 0
    for ticker in tickers:
        feat_path = os.path.join(feat_dir, f"{ticker}_features.parquet")
        if not os.path.exists(feat_path):
            skipped += 1
            continue
        try:
            features_df = pd.read_parquet(feat_path)
            features_df["date"] = pd.to_datetime(features_df["date"], errors="coerce")
            features_df = features_df.dropna(subset=["date"]).sort_values("date")

            # Drop any stale FII/DII columns before re-merge
            old_fii_cols = [c for c in FII_DII_FEATURE_COLUMNS if c in features_df.columns]
            if old_fii_cols:
                features_df = features_df.drop(columns=old_fii_cols)

            # Drop any stale global macro columns before re-merge
            old_global_cols = [c for c in GLOBAL_MACRO_FEATURE_COLUMNS if c in features_df.columns]
            if old_global_cols:
                features_df = features_df.drop(columns=old_global_cols)

            merged = _merge_fii_dii_into_symbol(features_df, fii_dii_df)
            merged = _merge_global_macro_into_symbol(merged, global_macro_df)
            merged.to_parquet(feat_path, index=False)
            ok += 1
        except Exception as exc:
            logger.warning("[MACRO] %s: merge failed — %s", ticker, exc)
            failed += 1

    logger.info(
        "[MACRO] per-symbol merge complete: %d ok, %d skipped (no feature file), %d failed",
        ok, skipped, failed,
    )


if __name__ == "__main__":
    build_macro_features()
