#!/usr/bin/env python3
# File: stocks/features/build_stock_features.py

import os
import glob
import pandas as pd
import talib

from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging

logger = setup_logging("stocks.build_features")


def _safe_ratio(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    denominator = denominator.replace(0, pd.NA)
    return numerator.div(denominator)


def _normalize_date_series(series: pd.Series) -> pd.Series:
    series = pd.to_datetime(series, errors="coerce")
    tz = getattr(series.dt, "tz", None)
    if tz is not None:
        series = series.dt.tz_convert(None)
    return series.dt.normalize().astype("datetime64[ns]")


def _apply_split_adjustments(df: pd.DataFrame, ticker: str, splits_df: pd.DataFrame | None) -> pd.DataFrame:
    if splits_df is None or splits_df.empty:
        return df

    adjusted = df.copy()
    adjusted.columns = adjusted.columns.str.lower()
    if "date" not in adjusted.columns:
        return adjusted

    ticker_splits = splits_df[splits_df["ticker"] == ticker].copy()
    if ticker_splits.empty:
        if "split_adjustment_factor" not in adjusted.columns:
            adjusted["split_adjustment_factor"] = 1.0
        return adjusted

    ticker_splits["date"] = _normalize_date_series(ticker_splits["date"])
    if "ratio" not in ticker_splits.columns and {"fromfactor", "tofactor"}.issubset(ticker_splits.columns.str.lower()):
        lower = {column.lower(): column for column in ticker_splits.columns}
        ticker_splits["ratio"] = pd.to_numeric(
            ticker_splits[lower["tofactor"]], errors="coerce"
        ) / pd.to_numeric(ticker_splits[lower["fromfactor"]], errors="coerce")
    ticker_splits["ratio"] = pd.to_numeric(
        ticker_splits.get("ratio"), errors="coerce")
    ticker_splits = ticker_splits.dropna(subset=["date", "ratio"])
    ticker_splits = ticker_splits[ticker_splits["ratio"] > 0]
    ticker_splits = ticker_splits[ticker_splits["ratio"] != 1]
    if ticker_splits.empty:
        if "split_adjustment_factor" not in adjusted.columns:
            adjusted["split_adjustment_factor"] = 1.0
        return adjusted

    adjusted["date"] = _normalize_date_series(adjusted["date"])
    if "split_adjustment_factor" not in adjusted.columns:
        adjusted["split_adjustment_factor"] = 1.0
    adjusted["split_adjustment_factor"] = pd.to_numeric(
        adjusted["split_adjustment_factor"], errors="coerce"
    ).fillna(1.0)

    target_factor = pd.Series(1.0, index=adjusted.index, dtype="float64")
    for split in ticker_splits.sort_values("date").itertuples(index=False):
        target_factor = target_factor.where(
            adjusted["date"] >= split.date, target_factor * float(split.ratio))

    incremental_factor = target_factor.div(
        adjusted["split_adjustment_factor"].replace(0, pd.NA)).fillna(1.0)
    price_columns = [column for column in ["open", "high",
                                           "low", "close"] if column in adjusted.columns]
    for column in price_columns:
        adjusted[column] = adjusted[column].div(
            incremental_factor.replace(0, pd.NA)).fillna(adjusted[column])
    if "volume" in adjusted.columns:
        adjusted["volume"] = adjusted["volume"].mul(incremental_factor)
    adjusted["split_adjustment_factor"] = target_factor
    logger.info(
        "%s: applied split adjustments to price history using %d split events",
        ticker,
        len(ticker_splits),
    )
    return adjusted.drop(columns=["split_adjustment_factor"], errors="ignore")


def build_stock_features(splits_df: pd.DataFrame | None = None):

    cfg = load_stocks_config()

    base_dir = cfg["output_dir"]
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    features_dir = os.path.join(base_dir, "features")

    os.makedirs(features_dir, exist_ok=True)

    min_rows = cfg.get("features", {}).get("min_rows", 100)
    ma_windows = cfg.get("features", {}).get("ma_windows", [3, 5, 10])
    zscore_window = cfg.get("features", {}).get("zscore_window", 20)
    momentum_window = cfg.get("features", {}).get("momentum_window", 10)
    volatility_window = cfg.get("features", {}).get("volatility_window", 10)

    price_col = cfg["price_column"].lower()
    date_col = cfg["date_column"].lower()

    pattern = os.path.join(ohlcv_dir, "*_ohlcv.parquet")
    files = glob.glob(pattern)

    if not files:
        logger.warning(f"No OHLCV files found in {ohlcv_dir}")
        return

    # Sector index OHLCV files share the same directory but must not be
    # processed as stocks — they lack volume and produce sparse/misleading
    # feature files. Sector indices are used as features FOR stocks, not
    # as stocks themselves.
    from stocks.data_validation.integrity_checks import resolve_asset_class
    underlyings = set(get_universe(cfg))

    for fpath in files:

        ticker = os.path.basename(fpath).split("_")[0].upper()

        if resolve_asset_class(ticker, cfg) == "index" or (underlyings and ticker not in underlyings):
            logger.debug("%s: skipping (sector index or not in underlyings)", ticker)
            continue

        try:
            df = pd.read_parquet(fpath)
        except Exception as e:
            logger.error(f"{ticker}: failed to read OHLCV → {e}")
            continue

        df = _apply_split_adjustments(df, ticker, splits_df)

        # -------------------------------
        # Normalize
        # -------------------------------
        df.columns = df.columns.str.lower()

        if len(df) < min_rows:
            logger.warning(f"{ticker}: insufficient data ({len(df)})")
            continue

        df = df.sort_values(date_col).reset_index(drop=True)

        # 🔥 DEBUG — VERY IMPORTANT
        logger.info(
            f"{ticker} OHLCV range → {df[date_col].min()} → {df[date_col].max()} | last close={df[price_col].iloc[-1]}"
        )

        # -------------------------------
        # TA FEATURES
        # -------------------------------

        df['rsi'] = talib.RSI(df[price_col], timeperiod=14)

        macd, macdsig, _ = talib.MACD(
            df[price_col], fastperiod=12, slowperiod=26, signalperiod=9)

        df['macd'] = macd
        df['macd_signal'] = macdsig

        df['atr'] = talib.ATR(df['high'], df['low'],
                              df[price_col], timeperiod=14)

        upper, middle, lower = talib.BBANDS(df[price_col], timeperiod=20)
        df['bb_upper'], df['bb_middle'], df['bb_lower'] = upper, middle, lower

        slowk, slowd = talib.STOCH(df['high'], df['low'], df[price_col])
        df['stoch_k'], df['stoch_d'] = slowk, slowd

        df['cci'] = talib.CCI(df['high'], df['low'],
                              df[price_col], timeperiod=14)

        df['mfi'] = talib.MFI(df['high'], df['low'],
                              df[price_col], df['volume'], timeperiod=14)

        df['obv'] = talib.OBV(df[price_col], df['volume'])

        # -------------------------------
        # Rolling features
        # -------------------------------

        for w in ma_windows:
            df[f"ma_{w}"] = df[price_col].rolling(window=w).mean()
            df[f"price_vs_ma_{w}"] = _safe_ratio(
                df[price_col] - df[f"ma_{w}"],
                df[f"ma_{w}"],
            )

        df['volatility'] = df[price_col].rolling(volatility_window).std()
        df['return_1d'] = df[price_col].pct_change(1)
        df['return_5d'] = df[price_col].pct_change(5)
        df['return_21d'] = df[price_col].pct_change(21)
        df['volume_zscore'] = (
            (df['volume'] - df['volume'].rolling(zscore_window).mean())
            / df['volume'].rolling(zscore_window).std()
        )

        df['zscore_close'] = (
            (df[price_col] - df[price_col].rolling(zscore_window).mean())
            / df[price_col].rolling(zscore_window).std()
        )

        df['momentum'] = df[price_col] - df[price_col].shift(momentum_window)

        df['high_low_spread'] = df['high'] - df['low']
        df['atr_pct'] = _safe_ratio(df['atr'], df[price_col])
        df['bb_width_pct'] = _safe_ratio(
            df['bb_upper'] - df['bb_lower'],
            df['bb_middle'],
        )

        feature_columns = [
            'rsi',
            'macd',
            'macd_signal',
            'atr',
            'bb_upper',
            'bb_middle',
            'bb_lower',
            'stoch_k',
            'stoch_d',
            'cci',
            'mfi',
            'obv',
            'volatility',
            'zscore_close',
            'momentum',
            'high_low_spread',
            'return_1d',
            'return_5d',
            'return_21d',
            'volume_zscore',
            'atr_pct',
            'bb_width_pct',
        ] + [f"ma_{w}" for w in ma_windows] + [f"price_vs_ma_{w}" for w in ma_windows]

        df['feature_coverage_ratio'] = df[feature_columns].notna().mean(axis=1)
        df['feature_quality_score'] = (
            df['feature_coverage_ratio'] * 100.0).round(2)
        df = df.dropna(subset=feature_columns).reset_index(drop=True)

        if df.empty:
            logger.warning(f"{ticker}: empty after dropna")
            continue

        # 🔥 FINAL DEBUG
        logger.info(
            f"{ticker} FEATURES FINAL → last date={df[date_col].iloc[-1]} | last close={df[price_col].iloc[-1]}"
        )

        # -------------------------------
        # Save
        # -------------------------------

        out_path = os.path.join(features_dir, f"{ticker}_features.parquet")

        try:
            df.to_parquet(out_path, index=False)
            logger.info(f"{ticker} features saved → {out_path}")
        except Exception as e:
            logger.error(f"{ticker}: save failed → {e}")


if __name__ == "__main__":
    build_stock_features()
