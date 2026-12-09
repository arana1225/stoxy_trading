"""
Coverage Levels — P1.8.5
--------------------------
Returns the coverage tier for any NSE symbol:

  tier_1_full    — NIFTY 50 universe: digest + predictions + signals + regime
                   + insiders + corp actions all present
  tier_2_partial — NIFTY 200 tail (positions 51-200): digest + signals + regime;
                   predictions usually NO_TRADE under 6-gate governance
  tier_3_minimal — NSE listed but outside top-200: OHLCV + basic fundamentals only
  out_of_coverage — unlisted / illiquid / unknown

Coverage tier is inferred from the presence of feature parquet files and the
configured universe in stocks_config.yaml.

Usage
-----
    from services.coverage.coverage_levels import get_coverage_level
    result = get_coverage_level("RELIANCE")
    # → {"tier": "tier_1_full", "symbol": "RELIANCE", "present_tools": [...]}
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# NIFTY 50 core — these symbols always get tier_1_full (when feature parquet exists)
# ---------------------------------------------------------------------------

_NIFTY50_SYMBOLS = {
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY",
    "HINDUNILVR", "KOTAKBANK", "SBIN", "AXISBANK", "BAJFINANCE",
    "LT", "BHARTIARTL", "ASIANPAINT", "MARUTI", "TITAN",
    "ULTRACEMCO", "NESTLEIND", "WIPRO", "TECHM", "HCLTECH",
    "POWERGRID", "NTPC", "ONGC", "COALINDIA", "TATAMOTORS",
    "TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "BPCL",
    "GRASIM", "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "DIVISLAB",
    "DRREDDY", "SUNPHARMA", "CIPLA", "EICHERMOT", "BAJAJFINSV",
    "BAJAJ-AUTO", "HERO MOTOCORP", "HEROMOTOCO", "BRITANNIA",
    "INDUSINDBK", "ITC", "M&M", "HDFCLIFE", "SBILIFE", "UPL",
    # Common aliases / additional large-caps
    "TATACONSUM", "ADANIGREEN", "NYKAA", "DMART", "ZOMATO",
    "PAYTM", "POLICYBZR", "IRCTC", "LODHA", "HDFCAMC",
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_features_dir() -> Optional[Path]:
    try:
        from core.config import load_stocks_config
        cfg = load_stocks_config()
        return Path(cfg.get("output_dir", "stocks/outputs")) / "features"
    except Exception:
        return None


def _get_configured_universe() -> set[str]:
    # Canonical app universe = NSE 500 (config-driven). A symbol in-universe but
    # without a feature parquet degrades to tier_3_minimal rather than
    # out_of_coverage (thin-stock graceful degradation), while signal-grade
    # (tier_1/2) stays gated on parquet/model existence below.
    try:
        from core.config import get_universe
        return set(get_universe())
    except Exception:
        return set()


@lru_cache(maxsize=1)
def _get_universe() -> set[str]:
    return _get_configured_universe()


def _has_feature_parquet(symbol: str) -> bool:
    features_dir = _get_features_dir()
    if features_dir is None:
        return False
    return (features_dir / f"{symbol}_features.parquet").exists()


def _has_model_artifacts(symbol: str) -> bool:
    try:
        from core.config import load_stocks_config
        cfg = load_stocks_config()
        model_dir = Path(cfg.get("output_dir", "stocks/outputs")) / "models"
        pattern = f"xgb_direction_t+*_{symbol}_v*.joblib"
        return any(model_dir.glob(pattern))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_coverage_level(symbol: str) -> dict:
    """
    Return coverage tier and available tools for a symbol.

    Returns:
        {
            "tier": "tier_1_full" | "tier_2_partial" | "tier_3_minimal" | "out_of_coverage",
            "symbol": str,
            "present_tools": list[str],
            "absent_tools": list[str],
            "reason": str,
        }
    """
    sym = symbol.upper().strip()

    universe = _get_universe()
    has_parquet = _has_feature_parquet(sym)
    has_models = _has_model_artifacts(sym)
    in_universe = sym in universe

    # Determine coverage tier
    if sym in _NIFTY50_SYMBOLS and (has_parquet or in_universe):
        tier = "tier_1_full"
        present_tools = [
            "get_symbol_digest", "get_predictions", "get_strategy_signals",
            "get_regime", "get_coverage_level",
        ]
        absent_tools: list[str] = []
        reason = "NIFTY 50 universe with full feature coverage"

    elif in_universe and has_parquet:
        # In universe (potentially NIFTY 200 tail) but may not have models
        tier = "tier_2_partial"
        present_tools = ["get_symbol_digest", "get_strategy_signals", "get_regime", "get_coverage_level"]
        absent_tools = []
        if has_models:
            present_tools.insert(1, "get_predictions")
        else:
            absent_tools = ["get_predictions"]
            present_tools.append("search_news")
        reason = "In configured universe with feature data; ML predictions may be NO_TRADE"

    elif has_parquet:
        # Feature parquet exists but not in current universe config
        tier = "tier_2_partial"
        present_tools = ["get_symbol_digest", "get_coverage_level"]
        absent_tools = ["get_predictions", "get_strategy_signals"]
        reason = "Feature data present but outside current universe config"

    elif in_universe:
        # Universe listed but no features built yet (new symbol)
        tier = "tier_3_minimal"
        present_tools = ["get_coverage_level"]
        absent_tools = ["get_symbol_digest", "get_predictions"]
        reason = "In universe config but feature parquet not yet built — run pipeline"

    else:
        # Not in universe and no feature data
        tier = "out_of_coverage"
        present_tools = ["web_search", "search_news", "get_coverage_level"]
        absent_tools = ["get_symbol_digest", "get_predictions", "get_strategy_signals", "get_regime"]
        reason = "Outside Stoxy's coverage universe — web search available for Pro+"

    return {
        "tier": tier,
        "symbol": sym,
        "present_tools": present_tools,
        "absent_tools": absent_tools,
        "reason": reason,
    }


def clear_coverage_cache() -> None:
    """Call at day boundary in long-running services."""
    _get_universe.cache_clear()
