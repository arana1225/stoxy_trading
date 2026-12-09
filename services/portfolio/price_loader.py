"""Normalized daily close-price series for symbols and NIFTY.

Returns a pandas Series indexed by datetime.date → float close. Handles the
inconsistent on-disk layouts (per-symbol capital 'Date'; NIFTY MultiIndex).
"""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger("stoxy.portfolio.price_loader")

_REPO_ROOT = Path(__file__).parent.parent.parent
_SYMBOL_DIR = _REPO_ROOT / "stocks" / "outputs" / "ohlcv_raw"
_NIFTY_PATH = _REPO_ROOT / "data" / "ohlcv" / "NIFTY50_ohlcv.parquet"


def _normalize(df: pd.DataFrame, *, date_col: str, close_col: str) -> pd.Series:
    out = df[[date_col, close_col]].copy()
    out[date_col] = pd.to_datetime(out[date_col], errors="coerce").dt.date
    out = out.dropna(subset=[date_col]).sort_values(date_col)
    return pd.Series(out[close_col].astype(float).values, index=out[date_col].values)


def close_on_or_before(series: pd.Series, d: date) -> Optional[float]:
    sub = series[[idx for idx in series.index if idx <= d]]
    if len(sub) == 0:
        return None
    return float(sub.iloc[-1])


def load_symbol_closes(symbol: str) -> Optional[pd.Series]:
    path = _SYMBOL_DIR / f"{symbol}_ohlcv.parquet"
    if not path.exists():
        logger.debug("no OHLCV for %s", symbol)
        return None
    try:
        df = pd.read_parquet(path)
        df.columns = [c if isinstance(c, str) else c[0] for c in df.columns]
        date_col = "Date" if "Date" in df.columns else "date"
        return _normalize(df, date_col=date_col, close_col="close")
    except Exception as exc:
        logger.warning("load_symbol_closes(%s) failed: %s", symbol, exc)
        return None


def load_nifty_closes() -> Optional[pd.Series]:
    if not _NIFTY_PATH.exists():
        return None
    try:
        df = pd.read_parquet(_NIFTY_PATH)
        # Flatten possible MultiIndex columns → take first level.
        df.columns = [c if isinstance(c, str) else c[0] for c in df.columns]
        date_col = "Date" if "Date" in df.columns else "date"
        close_col = "Close" if "Close" in df.columns else "close"
        return _normalize(df, date_col=date_col, close_col=close_col)
    except Exception as exc:
        logger.warning("load_nifty_closes failed: %s", exc)
        return None
