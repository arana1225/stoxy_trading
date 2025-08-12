import os
import glob
import pandas as pd
import talib

from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.build_features")

def build_stock_features():
    """
    Reads raw OHLCV (Parquet) for each ticker, computes technical features
    and targets, and writes a features Parquet per ticker.
    """
    cfg = load_stocks_config()
    base_dir     = cfg["output_dir"]
    ohlcv_dir    = os.path.join(base_dir, "ohlcv_raw")
    features_dir = os.path.join(base_dir, "features")
    os.makedirs(features_dir, exist_ok=True)

    # Configurable thresholds & windows
    min_rows          = cfg.get("features", {}).get("min_rows", 100)
    ma_windows        = cfg.get("features", {}).get("ma_windows", [3,5,10])
    zscore_window     = cfg.get("features", {}).get("zscore_window", 20)
    momentum_window   = cfg.get("features", {}).get("momentum_window", 10)
    volatility_window = cfg.get("features", {}).get("volatility_window", 10)
    price_col         = cfg["price_column"]
    date_col          = cfg["date_column"]
    dir_col           = cfg["direction_column"]

    pattern = os.path.join(ohlcv_dir, "*_ohlcv.parquet")
    files = glob.glob(pattern)
    if not files:
        logger.warning(f"No OHLCV files found with pattern: {pattern}")

    for fpath in files:
        ticker = os.path.basename(fpath).split("_")[0]
        try:
            df = pd.read_parquet(fpath)
        except Exception as e:
            logger.error(f"Failed to read OHLCV for {ticker}: {e}")
            continue

        if len(df) < min_rows:
            logger.warning(f"{ticker}: only {len(df)} rows (<{min_rows}), skipping")
            continue

        df = df.sort_values(date_col).reset_index(drop=True)

        # --- TA-Lib Indicators ---
        df['RSI'] = talib.RSI(df[price_col], timeperiod=14)
        macd, macdsig, _ = talib.MACD(df[price_col], fastperiod=12, slowperiod=26, signalperiod=9)
        df['MACD'] = macd; df['MACD_signal'] = macdsig
        df['ATR'] = talib.ATR(df['high'], df['low'], df[price_col], timeperiod=14)
        upper, middle, lower = talib.BBANDS(df[price_col], timeperiod=20)
        df['BB_upper'], df['BB_middle'], df['BB_lower'] = upper, middle, lower
        slowk, slowd = talib.STOCH(df['high'], df['low'], df[price_col])
        df['STOCH_K'], df['STOCH_D'] = slowk, slowd
        df['CCI'] = talib.CCI(df['high'], df['low'], df[price_col], timeperiod=14)
        df['MFI'] = talib.MFI(df['high'], df['low'], df[price_col], df['volume'], timeperiod=14)
        df['OBV'] = talib.OBV(df[price_col], df['volume'])

        # --- Moving Averages & Other Rolling Features ---
        for w in ma_windows:
            df[f"ma_{w}"] = df[price_col].rolling(window=w).mean()
        df['volatility']    = df[price_col].rolling(window=volatility_window).std()
        df['zscore_close']  = (df[price_col] - df[price_col].rolling(zscore_window).mean()) / df[price_col].rolling(zscore_window).std()
        df['momentum']      = df[price_col] - df[price_col].shift(momentum_window)
        df['high_low_spread'] = df['high'] - df['low']

        # --- Targets / Labels ---
        df[f"{price_col}_t+1"] = df[price_col].shift(-1)
        df[dir_col]            = (df[f"{price_col}_t+1"] > df[price_col]).astype(int)
        df[f"{price_col}_return"] = (df[f"{price_col}_t+1"] - df[price_col]) / df[price_col]

        # Drop NA rows created by rolling and shifts
        df = df.dropna().reset_index(drop=True)

        # Write to Parquet
        out_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        try:
            df.to_parquet(out_path, index=False)
            logger.info(f"Features for {ticker} written to {out_path}")
        except Exception as e:
            logger.error(f"Failed to save features for {ticker}: {e}")

if __name__ == "__main__":
    build_stock_features()
