"""
Factor Scores — P1.8.10
------------------------
Computes 5 impersonal factor scores (0–10) for a given NSE symbol.
Derived from existing feature parquets — no new ML model, no LLM call.

SEBI-safety rules (non-negotiable):
  - Scores are 0–10 numeric, displayed in neutral blue #3B5BDB bars
  - NO green/yellow/red color coding
  - NO aggregate/composite score
  - Label copy describes data, not direction ("Momentum reading" not "Strong momentum → buy")
  - Scores must be suppressed when advice_classifier.is_advice() returns True for the user message

Factor definitions:
  1. Momentum     — 1-month return percentile vs universe (0=bottom, 10=top)
  2. Trend        — 20d price vs 200d MA, normalized (0=far below, 10=far above)
  3. Volatility   — Inverse ATR percentile (0=highest vol, 10=lowest vol / most stable)
  4. Liquidity    — Volume z-score percentile (0=below avg volume, 10=high volume)
  5. Coverage     — Data quality composite (feature recency + model availability)

Public API
----------
    compute_factor_scores(symbol: str) -> FactorScores | None
    Each factor: {name, score, label, description}
    score is int 0–10, label is the display label (neutral language), description explains the number
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger("stoxy.signaling.factor_scores")


@dataclass
class FactorDimension:
    name: str          # e.g. "momentum"
    score: int         # 0–10
    label: str         # e.g. "Momentum"
    description: str   # e.g. "1-month return ranks in the top 20% of the universe"


@dataclass
class FactorScores:
    symbol: str
    factors: list[FactorDimension]
    as_of: str         # ISO date string of the most recent data point
    note: str = (
        "Factor scores describe quantitative data readings. "
        "They are not buy, sell, or hold signals."
    )


def _load_features(symbol: str) -> Optional[pd.DataFrame]:
    try:
        from core.config import load_stocks_config
        cfg = load_stocks_config()
        features_dir = os.path.join(cfg["output_dir"], "features")
        sym = symbol.upper()
        for fname in (f"{sym}_with_sentiment.parquet", f"{sym}_features.parquet"):
            fpath = os.path.join(features_dir, fname)
            if os.path.exists(fpath):
                return pd.read_parquet(fpath)
    except Exception as exc:
        logger.debug("_load_features(%s) failed: %s", symbol, exc)
    return None


def _percentile_score(value: float, series: pd.Series) -> int:
    """Return 0–10 score based on value's percentile in series."""
    if series.empty or pd.isna(value):
        return 5
    pct = float((series <= value).mean())
    return int(round(pct * 10))


def _inverted_percentile_score(value: float, series: pd.Series) -> int:
    """Return 0–10 score where lower value = higher score (for volatility)."""
    if series.empty or pd.isna(value):
        return 5
    pct = float((series >= value).mean())
    return int(round(pct * 10))


def _coverage_score(symbol: str, df: pd.DataFrame) -> int:
    """0–10 based on recency + model availability."""
    try:
        from services.coverage.coverage_levels import get_coverage_level
        cov = get_coverage_level(symbol)
        tier = cov.get("tier", "out_of_coverage")
        base = {"tier_1_full": 9, "tier_2_partial": 6, "tier_3_minimal": 3}.get(tier, 1)

        # Deduct 1 point if last date is more than 5 trading days stale
        if "date" in df.columns and not df.empty:
            last_date = pd.to_datetime(df["date"].max())
            import datetime
            days_stale = (pd.Timestamp.now() - last_date).days
            if days_stale > 7:
                base = max(0, base - 2)
        return min(10, base)
    except Exception:
        return 5


def compute_factor_scores(symbol: str) -> Optional[FactorScores]:
    """
    Compute factor scores for a symbol from its feature parquet.
    Returns None if feature data is unavailable.
    """
    df = _load_features(symbol)
    if df is None or df.empty:
        logger.debug("compute_factor_scores(%s): no feature data", symbol)
        return None

    df = df.sort_values("date") if "date" in df.columns else df

    # ---- 1. Momentum (1-month return percentile) ----
    momentum_score = 5
    momentum_desc = "1-month return data not available"
    try:
        if "return_21d" in df.columns:
            last_val = float(df["return_21d"].dropna().iloc[-1])
            series = df["return_21d"].dropna()
            momentum_score = _percentile_score(last_val, series)
            pct_rank = int(momentum_score * 10)
            momentum_desc = (
                f"1-month return ({last_val*100:.1f}%) ranks at the "
                f"{pct_rank}th percentile of the last {len(series)} trading days"
            )
    except Exception as exc:
        logger.debug("momentum score failed: %s", exc)

    # ---- 2. Trend (price vs moving average ratio) ----
    trend_score = 5
    trend_desc = "Trend data not available"
    try:
        # Prefer longer MA ratios; fall back to price/MA computation
        ratio = None
        ma_label = ""
        for ratio_col, label in (
            ("price_vs_ma_10", "10-day"),
            ("price_vs_ma_5", "5-day"),
            ("price_vs_ma_3", "3-day"),
        ):
            if ratio_col in df.columns:
                ratio = float(df[ratio_col].dropna().iloc[-1])
                ma_label = label
                break
        if ratio is None and "close" in df.columns:
            for ma_col, label in (("ma_10", "10-day"), ("ma_5", "5-day"), ("ma_3", "3-day")):
                if ma_col in df.columns:
                    last_close = float(df["close"].dropna().iloc[-1])
                    last_ma = float(df[ma_col].dropna().iloc[-1])
                    ratio = (last_close - last_ma) / last_ma if last_ma != 0 else 0.0
                    ma_label = label
                    break
        if ratio is not None:
            # Normalize: ±10% range → 0–10
            normalized = (ratio + 0.10) / 0.20
            trend_score = int(round(max(0.0, min(10.0, normalized * 10))))
            direction = "above" if ratio > 0 else "below"
            trend_desc = (
                f"Price is {abs(ratio)*100:.1f}% {direction} the {ma_label} moving average"
            )
    except Exception as exc:
        logger.debug("trend score failed: %s", exc)

    # ---- 3. Volatility (inverted ATR percentile — lower vol = higher score) ----
    volatility_score = 5
    volatility_desc = "Volatility data not available"
    try:
        for atr_col in ("atr_14", "ATR", "atr"):
            if atr_col in df.columns:
                series = df[atr_col].dropna()
                last_val = float(series.iloc[-1])
                volatility_score = _inverted_percentile_score(last_val, series)
                level = "low" if volatility_score >= 7 else "moderate" if volatility_score >= 4 else "elevated"
                volatility_desc = (
                    f"14-day ATR reading indicates {level} intraday range "
                    f"relative to recent history (score {volatility_score}/10 = lower volatility)"
                )
                break
    except Exception as exc:
        logger.debug("volatility score failed: %s", exc)

    # ---- 4. Liquidity (volume z-score percentile) ----
    liquidity_score = 5
    liquidity_desc = "Volume data not available"
    try:
        for vol_col in ("volume_zscore", "vol_zscore", "volume"):
            if vol_col in df.columns:
                series = df[vol_col].dropna()
                last_val = float(series.iloc[-1])
                if vol_col == "volume":
                    # Compute z-score on the fly
                    mean, std = float(series.rolling(60).mean().iloc[-1]), float(series.rolling(60).std().iloc[-1])
                    last_val = (last_val - mean) / std if std > 0 else 0.0
                    series = (series - series.rolling(60).mean()) / series.rolling(60).std().replace(0, 1)
                liquidity_score = _percentile_score(last_val, series)
                relative = "above" if last_val > 0 else "below"
                liquidity_desc = (
                    f"Recent volume is {abs(last_val):.1f}σ {relative} its 60-day average"
                )
                break
    except Exception as exc:
        logger.debug("liquidity score failed: %s", exc)

    # ---- 5. Coverage (data quality) ----
    coverage_score = _coverage_score(symbol, df)
    tier_labels = {
        (9, 10): "Full coverage — NIFTY 50 symbol with complete data and ML models",
        (6, 8): "Partial coverage — digest and strategy signals available; ML predictions limited",
        (3, 5): "Minimal coverage — basic OHLCV data only",
        (0, 2): "Limited coverage — data may be incomplete or stale",
    }
    coverage_desc = "Coverage data not available"
    for (low, high), label in tier_labels.items():
        if low <= coverage_score <= high:
            coverage_desc = label
            break

    as_of = ""
    try:
        if "date" in df.columns:
            as_of = str(df["date"].dropna().iloc[-1])[:10]
    except Exception:
        pass

    return FactorScores(
        symbol=symbol.upper(),
        as_of=as_of,
        factors=[
            FactorDimension(
                name="momentum",
                score=momentum_score,
                label="Momentum",
                description=momentum_desc,
            ),
            FactorDimension(
                name="trend",
                score=trend_score,
                label="Trend",
                description=trend_desc,
            ),
            FactorDimension(
                name="volatility",
                score=volatility_score,
                label="Volatility (stability)",
                description=volatility_desc,
            ),
            FactorDimension(
                name="liquidity",
                score=liquidity_score,
                label="Liquidity",
                description=liquidity_desc,
            ),
            FactorDimension(
                name="coverage",
                score=coverage_score,
                label="Data Coverage",
                description=coverage_desc,
            ),
        ],
    )
