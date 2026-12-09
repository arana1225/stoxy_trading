import os
import numpy as np
import pandas as pd
from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging

logger = setup_logging("stocks.features.corporate_actions")

# M&A feature columns that MUST exist in every symbol's feature parquet.
# If no M&A events exist for a ticker, these are zero-filled (not NaN).
MA_FEATURE_COLUMNS = [
    "ma_event_flag",          # 1 on the effective date of any M&A event
    "regime_post_merger",     # 1 from the effective date forward (structural break flag)
    "days_since_ma_event",    # trading days since last M&A event (NaN if none yet)
    "ma_is_acquirer",         # 1 if the ticker was the acquirer/surviving entity
    "ma_event_type_merger",       # one-hot: event_type == merger or amalgamation
    "ma_event_type_demerger",     # one-hot: event_type == demerger
    "ma_event_type_acquisition",  # one-hot: event_type == acquisition
    "ma_event_type_restructuring",# one-hot: event_type == restructuring
    "ma_n_events_trailing_252d",  # count of M&A events in trailing 252 trading days
]


def _normalize_date_series(series: pd.Series) -> pd.Series:
    series = pd.to_datetime(series, errors="coerce")
    tz = getattr(series.dt, "tz", None)
    if tz is not None:
        series = series.dt.tz_convert(None)
    series = series.dt.normalize()
    return series.astype("datetime64[ns]")


def _days_since_event(flag_series: pd.Series) -> pd.Series:
    flags = flag_series.fillna(0).astype(int).to_numpy()
    result = []
    last_seen = None
    for index, flag in enumerate(flags):
        if flag > 0:
            last_seen = index
            result.append(0.0)
        elif last_seen is None:
            result.append(np.nan)
        else:
            result.append(float(index - last_seen))
    return pd.Series(result, index=flag_series.index, dtype="float64")


def _load_ma_events(base_dir: str) -> pd.DataFrame:
    """Load M&A events parquet. Returns empty DataFrame if not found."""
    path = os.path.join(base_dir, "corporate_actions", "ma_events.parquet")
    if not os.path.exists(path):
        logger.warning(
            "[CORP] ma_events.parquet not found at %s — "
            "run fetch_ma_events first. M&A features will be zero-filled.", path
        )
        return pd.DataFrame()
    try:
        df = pd.read_parquet(path)
        df["date"] = _normalize_date_series(df["date"])
        return df.dropna(subset=["date"])
    except Exception as exc:
        logger.error("[CORP] Failed to load ma_events.parquet: %s", exc)
        return pd.DataFrame()


def _build_ma_features(ohlcv_df: pd.DataFrame, ticker: str, ma_df: pd.DataFrame) -> pd.DataFrame:
    """
    Stamp M&A feature columns into ohlcv_df for a single ticker.
    All columns are MANDATORY — zero-filled when no events exist.
    ohlcv_df must be sorted by date before calling.
    """
    # Drop only the exact MA_FEATURE_COLUMNS (not price MAs like ma_3, ma_5)
    stale = [c for c in MA_FEATURE_COLUMNS if c in ohlcv_df.columns]
    if stale:
        ohlcv_df = ohlcv_df.drop(columns=stale)

    # Filter to this ticker's events
    if ma_df.empty:
        ticker_events = pd.DataFrame()
    else:
        ticker_events = ma_df[ma_df["ticker"] == ticker].copy()

    if ticker_events.empty:
        # No events — zero-fill all MA columns
        for col in MA_FEATURE_COLUMNS:
            ohlcv_df[col] = 0.0
        logger.info("[CORP] %s: no M&A events — MA features zero-filled", ticker)
        return ohlcv_df

    # Build a date-indexed lookup of events
    ticker_events = ticker_events.sort_values("date").reset_index(drop=True)

    # ── ma_event_flag: 1 on the first trading day on or after each event date ──
    # Effective dates often fall on weekends/holidays; snap forward to first
    # trading day in the feature parquet so the flag is always visible to the model.
    trading_dates = ohlcv_df["date"].sort_values().values
    event_flag_dates = set()
    for ev_date in ticker_events["date"]:
        # Find the first trading day >= ev_date
        candidates = trading_dates[trading_dates >= ev_date.to_datetime64()]
        if len(candidates) > 0:
            event_flag_dates.add(pd.Timestamp(candidates[0]).normalize())
    ohlcv_df["ma_event_flag"] = ohlcv_df["date"].apply(
        lambda d: 1.0 if d in event_flag_dates else 0.0
    )

    # ── regime_post_merger: 1 from the first event's effective date forward ─
    # For symbols with multiple events, 1 from the earliest event onwards.
    first_event_date = ticker_events["date"].min()
    ohlcv_df["regime_post_merger"] = (ohlcv_df["date"] >= first_event_date).astype(float)

    # ── days_since_ma_event: trading-day count since last event ───────────
    ohlcv_df["days_since_ma_event"] = _days_since_event(ohlcv_df["ma_event_flag"])

    # ── ma_is_acquirer: 1 if the ticker was the acquirer on the most recent event ─
    # Use the most recent event's is_acquirer flag as a constant (doesn't change).
    latest_event = ticker_events.iloc[-1]
    ohlcv_df["ma_is_acquirer"] = float(bool(latest_event.get("is_acquirer", False)))

    # ── one-hot event_type columns ────────────────────────────────────────
    # Based on the most-impactful (latest) event type
    etype = str(latest_event.get("event_type", "")).lower()
    ohlcv_df["ma_event_type_merger"]       = 1.0 if etype in ("merger", "amalgamation") else 0.0
    ohlcv_df["ma_event_type_demerger"]     = 1.0 if etype == "demerger" else 0.0
    ohlcv_df["ma_event_type_acquisition"]  = 1.0 if etype == "acquisition" else 0.0
    ohlcv_df["ma_event_type_restructuring"]= 1.0 if etype == "restructuring" else 0.0

    # ── ma_n_events_trailing_252d: rolling count of event flags ──────────
    ohlcv_df["ma_n_events_trailing_252d"] = (
        ohlcv_df["ma_event_flag"].rolling(252, min_periods=1).sum()
    )

    n_events = int(ohlcv_df["ma_event_flag"].sum())
    logger.info(
        "[CORP] %s: %d M&A event(s) stamped | first_event=%s | post_merger_rows=%d",
        ticker, n_events, first_event_date.date(),
        int(ohlcv_df["regime_post_merger"].sum()),
    )
    return ohlcv_df


def build_corp_actions_features(dividends_df: pd.DataFrame = None, splits_df: pd.DataFrame = None):
    cfg = load_stocks_config()
    tickers = get_universe(cfg)

    base_dir = cfg["output_dir"]
    div_dir = os.path.join(base_dir, "corporate_actions", "dividends")
    split_dir = os.path.join(base_dir, "corporate_actions", "splits")
    features_dir = os.path.join(base_dir, "features")

    if dividends_df is None:
        logger.info("No dividends dataframe provided, reading from disk.")
        if os.path.isdir(div_dir):
            div_files = [os.path.join(div_dir, f) for f in os.listdir(div_dir) if f.endswith(".parquet")]
            dividends_df = pd.concat([pd.read_parquet(f) for f in div_files], ignore_index=True) if div_files else pd.DataFrame()
        else:
            dividends_df = pd.DataFrame()

    if splits_df is None:
        logger.info("No splits dataframe provided, reading from disk.")
        if os.path.isdir(split_dir):
            split_files = [os.path.join(split_dir, f) for f in os.listdir(split_dir) if f.endswith(".parquet")]
            splits_df = pd.concat([pd.read_parquet(f) for f in split_files], ignore_index=True) if split_files else pd.DataFrame()
        else:
            splits_df = pd.DataFrame()

    # Load M&A events once for the whole batch — mandatory check for every symbol
    ma_df = _load_ma_events(base_dir)

    for ticker in tickers:
        ohlcv_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        if not os.path.exists(ohlcv_path):
            logger.warning(f"{ticker}: OHLCV features missing, skipping.")
            continue

        ohlcv_df = pd.read_parquet(ohlcv_path)
        ohlcv_df["date"] = _normalize_date_series(ohlcv_df["date"])
        ohlcv_df = ohlcv_df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)

        # ── Dividends ───────────────────────────────────────────────────
        ticker_dividends_df = dividends_df[dividends_df["ticker"] == ticker] if not dividends_df.empty else pd.DataFrame()
        if not ticker_dividends_df.empty:
            div_df = ticker_dividends_df[["date", "amount"]].copy()
            div_df["date"] = _normalize_date_series(div_df["date"])
            div_df = div_df.dropna(subset=["date"])
            ohlcv_df = ohlcv_df.merge(div_df, on="date", how="left")
            ohlcv_df["dividend_amount"] = ohlcv_df["amount"].fillna(0)
            ohlcv_df.drop("amount", axis=1, inplace=True)
        else:
            ohlcv_df["dividend_amount"] = 0

        ohlcv_df["dividend_event_flag"] = (ohlcv_df["dividend_amount"] > 0).astype(float)
        ohlcv_df["dividend_rolling_63d"] = ohlcv_df["dividend_amount"].rolling(63, min_periods=1).sum()
        ohlcv_df["days_since_dividend"] = _days_since_event(ohlcv_df["dividend_event_flag"])

        # ── Splits ──────────────────────────────────────────────────────
        ticker_splits_df = splits_df[splits_df["ticker"] == ticker] if not splits_df.empty else pd.DataFrame()
        if not ticker_splits_df.empty:
            split_df = ticker_splits_df.copy()
            if "ratio" not in split_df.columns and {"fromFactor", "toFactor"}.issubset(split_df.columns):
                split_df["ratio"] = pd.to_numeric(split_df["toFactor"], errors="coerce") / pd.to_numeric(split_df["fromFactor"], errors="coerce")
            split_df = split_df[["date", "ratio"]]
            split_df["date"] = _normalize_date_series(split_df["date"])
            split_df = split_df.dropna(subset=["date"])
            ohlcv_df = ohlcv_df.merge(split_df, on="date", how="left")
            ohlcv_df["split_ratio"] = ohlcv_df["ratio"].fillna(1)
            ohlcv_df.drop("ratio", axis=1, inplace=True)
        else:
            ohlcv_df["split_ratio"] = 1

        ohlcv_df["split_event_flag"] = (ohlcv_df["split_ratio"] != 1).astype(float)
        ohlcv_df["days_since_split"] = _days_since_event(ohlcv_df["split_event_flag"])

        # ── M&A features — MANDATORY for every symbol ───────────────────
        ohlcv_df = _build_ma_features(ohlcv_df, ticker, ma_df)

        ohlcv_df["corp_actions_feature_coverage"] = ohlcv_df[
            ["dividend_event_flag", "split_event_flag", "ma_event_flag"]
        ].notna().mean(axis=1)

        ohlcv_df.to_parquet(ohlcv_path, index=False)
        logger.info(f"{ticker}: corporate actions merged into features.")


if __name__ == "__main__":
    build_corp_actions_features()
