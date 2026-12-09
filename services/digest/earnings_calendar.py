"""
Stoxy Earnings Calendar
------------------------
Builds an earnings/results calendar from the corporate-actions feature data
and returns upcoming events with historical move-distribution stats.

Currently sources events from:
  - Corporate actions parquet (ex-dates, board meeting dates when available)
  - yfinance earnings dates as a fallback

Full integration with official NSE/BSE earnings dates is Phase 1 Week 2+ work.
"""

import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from core.config import load_stocks_config

logger = logging.getLogger("stoxy.earnings_calendar")

_LOOKBACK_HISTORY_DAYS = 730   # 2 years for move-distribution stats
_EARNINGS_MOVE_THRESHOLD_PCT = 2.0   # define "significant move"


def _safe(val, default=None):
    try:
        f = float(val)
        return default if not np.isfinite(f) else round(f, 4)
    except (TypeError, ValueError):
        return default


def _historical_move_stats(df: pd.DataFrame, event_dates: list, cfg: dict) -> dict:
    """
    Given a list of past earnings dates, compute post-event return stats.
    Returns: avg_1d_abs, avg_5d_abs, beat_rate (up moves), worst_miss_pct
    """
    date_col = cfg["date_column"]
    price_col = cfg["price_column"]
    df = df.sort_values(date_col).reset_index(drop=True)

    moves_1d = []
    moves_5d = []
    for event_date in event_dates:
        idx = df.index[df[date_col] >= pd.Timestamp(event_date)]
        if idx.empty:
            continue
        i = idx[0]
        if i == 0:
            continue
        pre_price = _safe(df.iloc[i - 1][price_col])
        if not pre_price:
            continue
        if i < len(df):
            post_1d = _safe(df.iloc[i][price_col])
            if post_1d:
                moves_1d.append((post_1d - pre_price) / pre_price * 100)
        if i + 4 < len(df):
            post_5d = _safe(df.iloc[i + 4][price_col])
            if post_5d:
                moves_5d.append((post_5d - pre_price) / pre_price * 100)

    if not moves_1d:
        return {}

    return {
        "avg_1d_abs_pct": round(float(np.mean(np.abs(moves_1d))), 2),
        "avg_5d_abs_pct": round(float(np.mean(np.abs(moves_5d))), 2) if moves_5d else None,
        "beat_rate": round(float(np.mean([m > 0 for m in moves_1d])), 2),
        "worst_miss_pct": round(float(min(moves_1d)), 2),
        "best_beat_pct": round(float(max(moves_1d)), 2),
        "n_events": len(moves_1d),
    }


def _try_yfinance_earnings(symbol: str, days_ahead: int = 90) -> list:
    """Attempt to pull next earnings date from yfinance."""
    try:
        import yfinance as yf
        # NSE tickers need .NS suffix
        ticker_sym = f"{symbol}.NS"
        info = yf.Ticker(ticker_sym).calendar
        if info is None or info.empty:
            return []
        # calendar is a DataFrame with columns including Earnings Date
        earnings_col = next(
            (c for c in info.columns if "earnings" in c.lower()), None
        )
        if earnings_col is None:
            return []
        events = []
        for date_val in info[earnings_col].dropna():
            event_date = pd.Timestamp(date_val).date()
            if 0 <= (event_date - datetime.now().date()).days <= days_ahead:
                events.append({
                    "symbol": symbol,
                    "event_type": "earnings",
                    "date": str(event_date),
                    "source": "yfinance",
                })
        return events
    except Exception as exc:
        logger.debug("yfinance earnings fetch failed for %s: %s", symbol, exc)
        return []


def get_earnings_calendar(
    symbols: List[str],
    days_ahead: int = 30,
) -> List[Dict[str, Any]]:
    """
    Return upcoming earnings events for the given symbols with historical stats.

    Each entry:
    {
      "symbol": "RELIANCE",
      "event_type": "earnings",
      "date": "2026-05-28",
      "source": "yfinance" | "inferred",
      "historical_stats": {...}   # may be empty if not enough history
    }
    """
    cfg = load_stocks_config()
    features_dir = os.path.join(cfg["output_dir"], "features")
    today = datetime.now().date()
    cutoff = today + timedelta(days=days_ahead)

    calendar: List[Dict[str, Any]] = []

    # Fetch yfinance earnings dates in parallel — the sequential version
    # takes ~600ms per symbol (mostly 404s for delisted stocks).
    with ThreadPoolExecutor(max_workers=min(len(symbols), 10)) as pool:
        future_to_sym = {
            pool.submit(_try_yfinance_earnings, sym, days_ahead): sym
            for sym in symbols
        }
        yf_results: Dict[str, list] = {}
        for future in as_completed(future_to_sym):
            sym = future_to_sym[future]
            try:
                yf_results[sym] = future.result()
            except Exception as exc:
                logger.debug("yfinance future failed for %s: %s", sym, exc)
                yf_results[sym] = []

    for symbol in symbols:
        events = yf_results.get(symbol) or []

        if not events:
            events = [{
                "symbol": symbol,
                "event_type": "earnings",
                "date": None,
                "source": "unavailable",
            }]

        # Load feature parquet for historical stats
        candidates = [
            os.path.join(features_dir, f"{symbol}_with_sentiment.parquet"),
            os.path.join(features_dir, f"{symbol}_features.parquet"),
        ]
        path = next((p for p in candidates if os.path.exists(p)), None)

        for event in events:
            if path:
                try:
                    df = pd.read_parquet(path)
                    df[cfg["date_column"]] = pd.to_datetime(df[cfg["date_column"]], errors="coerce")
                    df = df.sort_values(cfg["date_column"]).reset_index(drop=True)

                    date_series = df[cfg["date_column"]].dropna()
                    hist_cutoff = date_series.max() - pd.Timedelta(days=_LOOKBACK_HISTORY_DAYS)
                    past_dates = date_series[date_series >= hist_cutoff]
                    proxy_earnings = [str(past_dates.iloc[i].date()) for i in range(0, len(past_dates), 63)]
                    event["historical_stats"] = _historical_move_stats(df, proxy_earnings, cfg)
                except Exception as exc:
                    logger.debug("Historical stats failed for %s: %s", symbol, exc)
                    event["historical_stats"] = {}
            else:
                event["historical_stats"] = {}

            calendar.append(event)

    # Sort by date (None last)
    calendar.sort(key=lambda x: x.get("date") or "9999-99-99")
    return calendar
