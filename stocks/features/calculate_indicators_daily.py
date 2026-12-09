#!/usr/bin/env python3
# File: features/update_indicators_daily.py

import os
import pandas as pd
import talib
import logging

from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.calculate_indicators_daily")


def update_indicators_for_latest():
    """
    Incrementally update technical indicators for newly added OHLCV rows.
    Reuses the same indicator definitions as calculate_indicators().
    """
    cfg = load_stocks_config()
    base_dir = cfg["output_dir"]
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    out_dir = os.path.join(base_dir, "features")
    os.makedirs(out_dir, exist_ok=True)

    ohlcv_files = [f for f in os.listdir(
        ohlcv_dir) if f.endswith("_ohlcv.parquet")]

    if not ohlcv_files:
        logger.warning("No OHLCV files found for daily indicator update")
        return

    for fname in ohlcv_files:
        ticker = fname.split("_")[0]
        ohlcv_path = os.path.join(ohlcv_dir, fname)
        out_path = os.path.join(out_dir, f"{ticker}_indicators.parquet")

        try:
            df_ohlcv = pd.read_parquet(ohlcv_path)
            if df_ohlcv.empty:
                continue

            df_ohlcv = df_ohlcv.sort_values(
                cfg["date_column"]).reset_index(drop=True)

            if os.path.exists(out_path):
                df_feat = pd.read_parquet(out_path)
                last_feat_date = pd.to_datetime(
                    df_feat[cfg["date_column"]]).max()
                df_new = df_ohlcv[df_ohlcv[cfg["date_column"]]
                                  > last_feat_date]
            else:
                df_feat = pd.DataFrame()
                df_new = df_ohlcv.copy()

            if df_new.empty:
                logger.info(f"[INDICATORS] {ticker}: already up to date")
                continue

            # To compute rolling indicators correctly, keep some lookback
            lookback = 50
            start_idx = max(0, df_ohlcv.index[df_ohlcv[cfg["date_column"]]
                            == df_new.iloc[0][cfg["date_column"]]][0] - lookback)
            df_calc = df_ohlcv.iloc[start_idx:].copy()

            # Columns
            close = df_calc[cfg.get("price_column", "close")]
            high = df_calc[cfg.get("high_column", "high")]
            low = df_calc[cfg.get("low_column", "low")]
            volume = df_calc[cfg.get("volume_column", "volume")]

            # --- SAME INDICATORS AS HISTORICAL ---
            df_calc["RSI"] = talib.RSI(close, timeperiod=14)
            macd, sig, _ = talib.MACD(close, 12, 26, 9)
            df_calc["MACD"] = macd
            df_calc["MACD_signal"] = sig
            df_calc["ATR"] = talib.ATR(high, low, close, 14)
            upper, mid, lowb = talib.BBANDS(close, 20)
            df_calc["BB_upper"] = upper
            df_calc["BB_middle"] = mid
            df_calc["BB_lower"] = lowb
            k, d = talib.STOCH(high, low, close)
            df_calc["STOCH_K"] = k
            df_calc["STOCH_D"] = d
            df_calc["CCI"] = talib.CCI(high, low, close, 14)
            df_calc["MFI"] = talib.MFI(high, low, close, volume, 14)
            df_calc["OBV"] = talib.OBV(close, volume)

            feats_cfg = cfg.get("features", {})
            for w in feats_cfg.get("ma_windows", [3, 5, 10]):
                df_calc[f"MA{w}"] = close.rolling(w).mean()

            df_calc["Volatility"] = close.rolling(
                feats_cfg.get("volatility_window", 10)).std()
            zwin = feats_cfg.get("zscore_window", 20)
            df_calc["Zscore"] = (
                close - close.rolling(zwin).mean()) / close.rolling(zwin).std()
            mwin = feats_cfg.get("momentum_window", 10)
            df_calc["Momentum"] = close - close.shift(mwin)
            df_calc["Spread"] = high - low

            df_calc.dropna(inplace=True)

            df_append = df_calc[df_calc[cfg["date_column"]]
                                >= df_new.iloc[0][cfg["date_column"]]]

            df_final = pd.concat([df_feat, df_append], ignore_index=True)
            df_final = df_final.drop_duplicates(
                subset=[cfg["date_column"]]).sort_values(cfg["date_column"])

            df_final.to_parquet(out_path, index=False)
            logger.info(
                f"[INDICATORS] {ticker}: appended {len(df_append)} rows")

        except Exception as e:
            logger.error(f"[INDICATORS] {ticker} failed: {e}", exc_info=True)
