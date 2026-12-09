"""
Phase 5 — Target Engineering
------------------------------
Builds alternative regression targets for targeted ML predictions:

  excess_return_t+h   = log_return_t+h(symbol) − log_return_t+h(^NSEI)
  vol_adjusted_return = log_return_t+h(symbol)  / ATR_14(t)

Both targets remove dominant systematic factors so a model is forced to
learn genuine symbol-specific alpha rather than "did the market go up?"

Design constraints
------------------
- NIFTY returns are fetched once per session (process-level cache, same
  pattern as portfolio_decomposer.py beta fetch).
- All shifts happen inside this module — callers receive a DataFrame with
  no future data leaked; the target column is positional shift(-h) which
  is safe as long as it is dropped from X_features before training.
- ATR_14 is the `atr` column already present in feature parquets.
  If absent, a 14-period EWM approximation is computed from OHLC.
- When NIFTY data is unavailable (network failure), excess_return falls
  back to raw log_return (logged as WARNING, not error) so training can
  continue without NIFTY data in offline/CI environments.
"""

import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Optional

import numpy as np
import pandas as pd

from core.logging_utils import setup_logging

logger = setup_logging("stocks.target_engineering")

# ─────────────────────────────────────────────────────────────────────────────
# NIFTY index cache (one fetch per process, refreshed at day boundary)
# ─────────────────────────────────────────────────────────────────────────────

_nifty_cache: Optional[pd.Series] = None   # index=date (tz-naive), values=log_return
_nifty_cache_date: Optional[str] = None    # YYYY-MM-DD when cache was filled


def _fetch_nifty_log_returns(lookback_days: int = 2000) -> Optional[pd.Series]:
    """
    Fetch ^NSEI daily log returns from yfinance.
    Returns a Series with tz-naive date index and float log_return values.
    Returns None on any failure so callers can degrade gracefully.
    """
    try:
        import yfinance as yf
        ticker = yf.Ticker("^NSEI")
        hist = ticker.history(period=f"{lookback_days}d")
        if hist.empty:
            logger.warning("[TARGET] ^NSEI yfinance returned empty history")
            return None
        close = hist["Close"].copy()
        close.index = pd.to_datetime(close.index).tz_localize(None)
        log_ret = np.log(close / close.shift(1))
        log_ret.name = "nifty_log_return"
        log_ret = log_ret.dropna()
        logger.info("[TARGET] ^NSEI log returns fetched: %d rows (%s → %s)",
                    len(log_ret), log_ret.index[0].date(), log_ret.index[-1].date())
        return log_ret
    except Exception as exc:
        logger.warning("[TARGET] Failed to fetch ^NSEI returns: %s", exc)
        return None


def get_nifty_log_returns(lookback_days: int = 2000) -> Optional[pd.Series]:
    """Return cached NIFTY log returns, refreshing once per calendar day."""
    global _nifty_cache, _nifty_cache_date
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if _nifty_cache is not None and _nifty_cache_date == today:
        return _nifty_cache
    _nifty_cache = _fetch_nifty_log_returns(lookback_days)
    _nifty_cache_date = today
    return _nifty_cache


def clear_nifty_cache() -> None:
    """Invalidate the NIFTY cache — call at day boundaries in long-running services."""
    global _nifty_cache, _nifty_cache_date
    _nifty_cache = None
    _nifty_cache_date = None


# ─────────────────────────────────────────────────────────────────────────────
# Horizon log-return helpers
# ─────────────────────────────────────────────────────────────────────────────

def _log_return_h(close: pd.Series, h: int) -> pd.Series:
    """h-period forward log return: log(close[t+h] / close[t])."""
    return np.log(close.shift(-h) / close)


def _atr_series(df: pd.DataFrame, window: int = 14) -> pd.Series:
    """
    Return ATR series from feature DataFrame.
    Uses precomputed `atr` column if present; otherwise computes 14-period
    EWM from high/low/close as a fallback.
    """
    if "atr" in df.columns:
        return df["atr"].copy()
    # Fallback: compute true range then EWM
    if all(c in df.columns for c in ("high", "low", "close")):
        prev_close = df["close"].shift(1)
        tr = pd.concat([
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"]  - prev_close).abs(),
        ], axis=1).max(axis=1)
        return tr.ewm(span=window, min_periods=window).mean()
    raise KeyError("Cannot compute ATR: missing 'atr', 'high', 'low', 'close' columns")


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def build_excess_return_target(
    df: pd.DataFrame,
    horizon: int,
    *,
    date_col: str = "date",
    close_col: str = "close",
    nifty_returns: Optional[pd.Series] = None,
) -> pd.Series:
    """
    Compute excess return target for one horizon.

    excess_return_t+h = log(close[t+h] / close[t]) − sum(nifty_log_return[t+1..t+h])

    When nifty_returns is None (network failure), falls back to raw log_return
    with a WARNING. The returned column is named `excess_return_t+{h}`.

    The returned Series has the same index as `df`; the last `h` rows will
    be NaN (no future data available) and must be dropped before training.
    """
    sym_lr = _log_return_h(df[close_col], horizon)

    if nifty_returns is None:
        logger.warning(
            "[TARGET] excess_return t+%d: NIFTY data unavailable — falling back to raw log_return",
            horizon,
        )
        result = sym_lr
    else:
        # Build rolling h-day sum of NIFTY log returns aligned to df dates
        dates = pd.to_datetime(df[date_col]).dt.tz_localize(None)
        nifty_aligned = nifty_returns.reindex(dates, method="ffill")
        # sum of daily nifty returns over [t+1 .. t+h] ≈ shift forward then rolling
        nifty_fwd_sum = (
            nifty_aligned
            .shift(-1)           # move to t+1
            .rolling(window=horizon, min_periods=horizon)
            .sum()
            .shift(-(horizon - 1))  # realign: rolling looks backward, we need forward
        )
        nifty_fwd_sum.index = df.index
        result = sym_lr - nifty_fwd_sum

    result.name = f"excess_return_t+{horizon}"
    return result


def build_vol_adjusted_return_target(
    df: pd.DataFrame,
    horizon: int,
    *,
    close_col: str = "close",
    atr_window: int = 14,
) -> pd.Series:
    """
    Compute vol-adjusted return target for one horizon.

    vol_adjusted_return_t+h = log(close[t+h] / close[t]) / ATR_14[t]

    ATR_14 normalizes the return by contemporaneous local volatility, so the
    model learns risk-adjusted outperformance not raw price moves.

    The returned Series is named `vol_adj_return_t+{h}`.
    ATR values of zero (or NaN) produce NaN — these rows are dropped before training.
    """
    sym_lr = _log_return_h(df[close_col], horizon)
    atr = _atr_series(df, window=atr_window)
    # Replace zero ATR with NaN to avoid inf
    atr_safe = atr.replace(0, np.nan)
    result = sym_lr / atr_safe
    result.name = f"vol_adj_return_t+{horizon}"
    return result


def add_phase5_targets(
    df: pd.DataFrame,
    horizons: list[int],
    *,
    date_col: str = "date",
    close_col: str = "close",
    nifty_returns: Optional[pd.Series] = None,
    include_excess_return: bool = True,
    include_vol_adjusted: bool = True,
) -> pd.DataFrame:
    """
    Add all Phase 5 regression targets to a feature DataFrame.

    Returns a new DataFrame (does not modify in place).
    Appended columns:
      - `excess_return_t+{h}`   for each h in horizons  (if include_excess_return)
      - `vol_adj_return_t+{h}`  for each h in horizons  (if include_vol_adjusted)

    These columns are the regression targets — they must be excluded from X
    before any model training.  strip_target_like_columns() in leakage_guard.py
    will catch them by the t+{h} suffix pattern.
    """
    out = df.copy()
    for h in horizons:
        if include_excess_return:
            out[f"excess_return_t+{h}"] = build_excess_return_target(
                df, h,
                date_col=date_col,
                close_col=close_col,
                nifty_returns=nifty_returns,
            )
        if include_vol_adjusted:
            out[f"vol_adj_return_t+{h}"] = build_vol_adjusted_return_target(
                df, h,
                close_col=close_col,
            )
    return out
