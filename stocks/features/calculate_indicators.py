import os
import glob
import pandas as pd
import talib

from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.calculate_indicators")


def calculate_indicators():
    """
    For each raw OHLCV Parquet in `<output_dir>/ohlcv_raw/`, compute technical indicators
    and save a new Parquet file named `{ticker}_indicators.parquet` under `<output_dir>/features/`.
    Supports files ending with '_ohlcv.parquet' or '_day.parquet'.
    """
    cfg = load_stocks_config()
    base_dir = cfg["output_dir"]
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    out_dir = os.path.join(base_dir, "features")
    os.makedirs(out_dir, exist_ok=True)
    # Match both *_ohlcv.parquet and *_day.parquet for flexibility
    pattern_ohlcv = os.path.join(ohlcv_dir, "*_ohlcv.parquet")
    pattern_day = os.path.join(ohlcv_dir, "*_day.parquet")
    files = glob.glob(pattern_ohlcv) + glob.glob(pattern_day)
    if not files:
        logger.warning(
            f"No OHLCV files found in {ohlcv_dir} matching *_ohlcv.parquet or *_day.parquet")
        return

    for fpath in files:
        # Extract ticker safely (everything before the first underscore)
        ticker = os.path.basename(fpath).split("_")[0]
        out_path = os.path.join(out_dir, f"{ticker}_indicators.parquet")
        if os.path.exists(out_path):
            logger.debug(
                f"Skipping {ticker}: indicators already exist at {out_path}")
            continue

        try:
            df = pd.read_parquet(fpath)
            if df.empty:
                logger.warning(f"{ticker}: No data in {fpath}, skipping")
                continue

            df = df.sort_values(cfg["date_column"]).reset_index(drop=True)
            # Use config-driven or default (lowercase) columns
            close_col = cfg.get("price_column", "close")
            high_col = cfg.get("high_column", "high")
            low_col = cfg.get("low_column", "low")
            volume_col = cfg.get("volume_column", "volume")
            # --- TA-Lib Indicators ---
            close = df[close_col]
            high = df[high_col]
            low = df[low_col]
            volume = df[volume_col]
            df["RSI"] = talib.RSI(close, timeperiod=14)
            macd, sig, _ = talib.MACD(
                close, fastperiod=12, slowperiod=26, signalperiod=9)
            df["MACD"] = macd
            df["MACD_signal"] = sig
            df["ATR"] = talib.ATR(high, low, close, timeperiod=14)
            upper, mid, lowb = talib.BBANDS(close, timeperiod=20)
            df["BB_upper"] = upper
            df["BB_middle"] = mid
            df["BB_lower"] = lowb
            stk_k, stk_d = talib.STOCH(high, low, close)
            df["STOCH_K"] = stk_k
            df["STOCH_D"] = stk_d
            df["CCI"] = talib.CCI(high, low, close, timeperiod=14)
            df["MFI"] = talib.MFI(high, low, close, volume, timeperiod=14)
            df["OBV"] = talib.OBV(close, volume)

            # --- Custom Rolling Features (configurable) ---
            feats_cfg = cfg.get("features", {})
            for w in feats_cfg.get("ma_windows", [3, 5, 10]):
                df[f"MA{w}"] = close.rolling(window=w).mean()
            df["Volatility"] = close.rolling(
                window=feats_cfg.get("volatility_window", 10)).std()
            zwin = feats_cfg.get("zscore_window", 20)
            df["Zscore"] = (close - close.rolling(zwin).mean()
                            ) / close.rolling(zwin).std()
            mwin = feats_cfg.get("momentum_window", 10)
            df["Momentum"] = close - close.shift(mwin)
            df["Spread"] = high - low
            df.columns = df.columns.str.lower()
            # --- Defensive check for 'date' column ---
            if 'date' not in df.columns:
                logger.error(
                    f"{ticker}: Date column missing after feature engineering! Not saving file.")
                continue

            df.dropna(inplace=True)
            df.to_parquet(out_path, index=False)
            logger.info(
                f"{ticker}: Indicators computed and saved to {out_path}")

        except Exception as e:
            logger.error(f"{ticker}: Failed to compute indicators: {e}")


if __name__ == "__main__":
    calculate_indicators()
