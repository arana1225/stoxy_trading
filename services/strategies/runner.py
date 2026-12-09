"""
Strategy Signal Runner
-----------------------
Loads feature parquet for each symbol, runs each registered strategy,
and returns consolidated live signals.
"""

import copy
import logging
import os
from datetime import date
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from core.config import load_stocks_config, get_universe
from services.strategies import STRATEGY_REGISTRY

logger = logging.getLogger("stoxy.strategy.runner")


def _load_symbol_df(symbol: str, features_dir: str) -> Optional[pd.DataFrame]:
    for fname in [f"{symbol}_with_sentiment.parquet", f"{symbol}_features.parquet"]:
        path = os.path.join(features_dir, fname)
        if os.path.exists(path):
            try:
                df = pd.read_parquet(path)
                df["date"] = pd.to_datetime(df.get("date", df.index), errors="coerce")
                return df.sort_values("date").reset_index(drop=True)
            except Exception as exc:
                logger.debug("Failed to load %s: %s", path, exc)
    return None


def _today_key() -> str:
    """Trading-day scope for the signal cache. Feature parquets refresh once at EOD,
    so a calendar-day key recomputes at most once per day and serves every later call
    that day from cache. Never read this as the data's as_of — it only scopes the cache."""
    return date.today().isoformat()


@lru_cache(maxsize=256)
def _cached_strategy_signals(
    strategy_name: str,
    symbols_key: Optional[Tuple[str, ...]],
    day: str,
) -> Dict[str, Any]:
    """Per-(strategy, symbols, day) memoised compute. `day` busts the cache at EOD.
    Returns the canonical object; callers deepcopy before mutating."""
    return _compute_strategy_signals(
        strategy_name,
        symbols=list(symbols_key) if symbols_key else None,
    )


def get_strategy_signals(
    strategy_name: str,
    symbols: Optional[List[str]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Run a single strategy across the given symbols (or the full universe).

    Cached per (strategy, symbols, trading-day) — the full-universe parquet scan is
    the slow part and the inputs only change at EOD, so repeat calls (and concurrent
    callers) are served instantly instead of re-reading hundreds of parquets. A
    deepcopy is returned so a consumer mutating its result can't poison the cache.

    Returns:
    {
      "strategy": "nifty_momentum",
      "metadata": {...},
      "signals": [...],
      "symbol_count": int,
    }
    """
    # Non-default kwargs change the result and are rare — never serve them from the
    # day cache (which is keyed only on strategy+symbols+day).
    if kwargs:
        return _compute_strategy_signals(strategy_name, symbols=symbols, **kwargs)

    symbols_key = (
        tuple(sorted(s.upper() for s in symbols)) if symbols else None
    )
    return copy.deepcopy(
        _cached_strategy_signals(strategy_name, symbols_key, _today_key())
    )


def _compute_strategy_signals(
    strategy_name: str,
    symbols: Optional[List[str]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Uncached compute: load feature parquets and run one strategy. See
    get_strategy_signals for the cached public entry point."""
    cls = STRATEGY_REGISTRY.get(strategy_name)
    if cls is None:
        return {"error": f"unknown_strategy:{strategy_name}"}

    cfg = load_stocks_config()
    features_dir = os.path.join(cfg["output_dir"], "features")
    universe = symbols or get_universe(cfg)

    symbol_data: Dict[str, pd.DataFrame] = {}
    for sym in universe:
        df = _load_symbol_df(sym, features_dir)
        if df is not None:
            symbol_data[sym] = df

    if not symbol_data:
        return {
            "strategy": strategy_name,
            "metadata": cls.metadata(),
            "signals": [],
            "symbol_count": 0,
            "warning": "no_feature_data_found",
        }

    instance = cls()
    try:
        signals = instance.signals(symbol_data, **kwargs)
    except Exception as exc:
        logger.exception("Strategy %s failed: %s", strategy_name, exc)
        return {"strategy": strategy_name, "error": str(exc)}

    return {
        "strategy": strategy_name,
        "metadata": cls.metadata(),
        "signals": signals,
        "symbol_count": len(symbol_data),
    }


def get_all_strategy_signals(
    symbols: Optional[List[str]] = None,
    **kwargs,
) -> List[Dict[str, Any]]:
    """Run every registered strategy and return combined results."""
    return [
        get_strategy_signals(name, symbols=symbols, **kwargs)
        for name in STRATEGY_REGISTRY
    ]
