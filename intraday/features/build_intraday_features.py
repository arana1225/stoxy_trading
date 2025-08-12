# intraday/features/build_intraday_features.py

import os
import glob
import pandas as pd
import talib

from core.config import load_intraday_config
from core.logging_utils import setup_logging

def build_intraday_features():
    cfg      = load_intraday_config()
    base_dir = cfg["output_dir"]
    raw_dir  = os.path.join(base_dir, "raw", "zerodha")
    feat_dir = os.path.join(base_dir, "features")
    os.makedirs(feat_dir, exist_ok=True)

    log_path = os.path.join(base_dir, "logs", "build_intraday_features.log")
    logger   = setup_logging("intraday.build_features", log_file=log_path)
    logger.info("Starting intraday feature build")

    # Configurable parameters
    rsi_period       = cfg["features"].get("rsi_period", 14)
    macd_cfg         = cfg["features"].get("macd", {})
    macd_fast        = macd_cfg.get("fast", 12)
    macd_slow        = macd_cfg.get("slow", 26)
    macd_signal      = macd_cfg.get("signal", 9)
    ma_windows       = cfg["features"].get("ma_windows", [5, 10])
    zscore_window    = cfg["features"].get("zscore_window", 20)
    momentum_window  = cfg["features"].get("momentum_window", 10)
    volatility_window= cfg["features"].get("volatility_window", 10)
    bbands_period    = cfg["features"].get("bbands_period", 20)

    date_col   = cfg.get("date_column", "Date").lower()
    ticker_col = cfg.get("ticker_column", "Ticker").lower()
    interval   = cfg["zerodha"].get("interval", "5minute")

    pattern = os.path.join(raw_dir, f"*_{interval}.parquet")
    files   = glob.glob(pattern)
    if not files:
        logger.warning(f"No raw intraday files found for pattern: {pattern}")

    for fpath in files:
        symbol = os.path.basename(fpath).split("_")[0]
        try:
            df = pd.read_parquet(fpath)
            if df.empty:
                logger.warning(f"{symbol}: empty data, skipping")
                continue

            # Normalize column names to lowercase
            df.columns = [c.lower() for c in df.columns]
            df = df.sort_values(date_col).reset_index(drop=True)

            close  = df["close"]
            high   = df["high"]
            low    = df["low"]
            volume = df["volume"]

            # --- TA-Lib Indicators ---
            df["rsi"]          = talib.RSI(close, timeperiod=rsi_period)
            macd, sig, _       = talib.MACD(close, fastperiod=macd_fast,
                                             slowperiod=macd_slow,
                                             signalperiod=macd_signal)
            df["macd"]         = macd
            df["macd_signal"]  = sig
            df["atr"]          = talib.ATR(high, low, close, timeperiod=rsi_period)
            up, mid, lowb      = talib.BBANDS(close, timeperiod=bbands_period)
            df["bb_upper"]     = up
            df["bb_middle"]    = mid
            df["bb_lower"]     = lowb
            stoch_k, stoch_d   = talib.STOCH(high, low, close)
            df["stoch_k"]      = stoch_k
            df["stoch_d"]      = stoch_d
            df["cci"]          = talib.CCI(high, low, close, timeperiod=rsi_period)
            df["mfi"]          = talib.MFI(high, low, close, volume, timeperiod=rsi_period)
            df["obv"]          = talib.OBV(close, volume)

            # --- Rolling/Momentum Features ---
            for w in ma_windows:
                df[f"close_{w}ma"] = close.rolling(window=w).mean()
                df[f"vol_{w}ma"]   = volume.rolling(window=w).mean()
            df["high_low_spread"]   = high - low
            df["zscore_close"]      = (close - close.rolling(zscore_window).mean()) / close.rolling(zscore_window).std()
            df["momentum"]          = close - close.shift(momentum_window)
            df["volatility"]        = close.rolling(window=volatility_window).std()

            # --- Targets ---
            df["next_close"]     = close.shift(-1)
            df["next_direction"] = (df["next_close"] > close).astype(int)
            df["next_return"]    = (df["next_close"] - close) / close

            # Drop NaNs from rolling/window/shift
            df = df.dropna().reset_index(drop=True)

            out_path = os.path.join(feat_dir, f"{symbol}_features.parquet")
            df.to_parquet(out_path, index=False)
            logger.info(f"{symbol}: features saved to {out_path}")

        except Exception as e:
            logger.error(f"{symbol}: feature build failed: {e}")

if __name__ == "__main__":
    build_intraday_features()
