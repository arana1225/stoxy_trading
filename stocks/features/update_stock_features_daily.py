#!/usr/bin/env python3
# File: features/update_stock_features_daily.py

import os
import pandas as pd
import talib

from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.update_stock_features_daily")


def update_stock_features_for_latest():
    """
    Incrementally update stock features for newly added OHLCV rows.
    Uses SAME feature definitions as build_stock_features(),
    but DOES NOT compute targets.
    """
    cfg = load_stocks_config()
    base_dir = cfg["output_dir"]
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    features_dir = os.path.join(base_dir, "features")
    os.makedirs(features_dir, exist_ok=True)

    price_col = cfg["price_column"].lower()
    date_col = cfg["date_column"].lower()

    ma_windows = cfg.get("features", {}).get("ma_windows", [3, 5, 10])
    zscore_window = cfg.get("features", {}).get("zscore_window", 20)
    momentum_window = cfg.get("features", {}).get("momentum_window", 10)
    volatility_window = cfg.get("features", {}).get("volatility_window", 10)

    for fname in os.listdir(ohlcv_dir):
        if not fname.endswith("_ohlcv.parquet"):
            continue

        ticker = fname.split("_")[0].upper()
        ohlcv_path = os.path.join(ohlcv_dir, fname)
        feat_path = os.path.join(features_dir, f"{ticker}_features.parquet")

        try:
            df_ohlcv = pd.read_parquet(ohlcv_path)
            if df_ohlcv.empty:
                continue

            df_ohlcv.columns = df_ohlcv.columns.str.lower()
            df_ohlcv = df_ohlcv.sort_values(date_col).reset_index(drop=True)

            if os.path.exists(feat_path):
                df_feat = pd.read_parquet(feat_path)
                last_feat_date = pd.to_datetime(df_feat[date_col]).max()
                df_new = df_ohlcv[df_ohlcv[date_col] > last_feat_date]
            else:
                df_feat = pd.DataFrame()
                df_new = df_ohlcv.copy()

            if df_new.empty:
                logger.info(f"[FEATURES] {ticker}: already up to date")
                continue

            # Keep lookback for rolling correctness
            lookback = 70
            start_idx = max(
                0,
                df_ohlcv.index[df_ohlcv[date_col]
                               == df_new.iloc[0][date_col]][0]
                - lookback
            )
            df_calc = df_ohlcv.iloc[start_idx:].copy()

            close = df_calc[price_col]
            high = df_calc["high"]
            low = df_calc["low"]
            volume = df_calc["volume"]

            # --- SAME FEATURES AS TRAINING ---
            df_calc["rsi"] = talib.RSI(close, 14)
            macd, macdsig, _ = talib.MACD(close, 12, 26, 9)
            df_calc["macd"] = macd
            df_calc["macd_signal"] = macdsig
            df_calc["atr"] = talib.ATR(high, low, close, 14)

            upper, middle, lower = talib.BBANDS(close, 20)
            df_calc["bb_upper"] = upper
            df_calc["bb_middle"] = middle
            df_calc["bb_lower"] = lower

            k, d = talib.STOCH(high, low, close)
            df_calc["stoch_k"] = k
            df_calc["stoch_d"] = d

            df_calc["cci"] = talib.CCI(high, low, close, 14)
            df_calc["mfi"] = talib.MFI(high, low, close, volume, 14)
            df_calc["obv"] = talib.OBV(close, volume)

            for w in ma_windows:
                df_calc[f"ma_{w}"] = close.rolling(w).mean()

            df_calc["volatility"] = close.rolling(volatility_window).std()
            df_calc["zscore_close"] = (
                close - close.rolling(zscore_window).mean()
            ) / close.rolling(zscore_window).std()

            df_calc["momentum"] = close - close.shift(momentum_window)
            df_calc["high_low_spread"] = high - low

            df_calc = df_calc.dropna()

            df_append = df_calc[df_calc[date_col] >= df_new.iloc[0][date_col]]

            df_final = (
                pd.concat([df_feat, df_append], ignore_index=True)
                .drop_duplicates(subset=[date_col])
                .sort_values(date_col)
            )

            df_final.to_parquet(feat_path, index=False)
            logger.info(
                f"[FEATURES] {ticker}: appended {len(df_append)} rows"
            )

        except Exception as e:
            logger.error(f"[FEATURES] {ticker} failed: {e}", exc_info=True)
