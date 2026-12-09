#!/usr/bin/env python3
"""
Recommendation evaluation helpers:
 - generate_actual_recommendation_labels: label actual BUY/HOLD/SELL from realized future prices
 - compute_recommendation_accuracy: % match between model vs actual labels, per horizon
 - calibration_summary: optional Brier/ECE-style summary for direction probabilities
"""
from __future__ import annotations
from typing import Dict, List, Optional, Any
import numpy as np
import pandas as pd

try:
    from sklearn.calibration import calibration_curve
    from sklearn.metrics import brier_score_loss
except Exception:
    calibration_curve = None
    brier_score_loss = None


def get_actual_recommendation(
    start_price: float,
    future_price: float,
    threshold: float = 0.02
) -> str:
    """
    Turn realized move into BUY/HOLD/SELL:
      - BUY  if return >= +threshold
      - SELL if return <= -threshold
      - HOLD otherwise
    threshold is a decimal (0.02 == 2%).
    """
    if start_price is None or future_price is None:
        return None
    if start_price <= 0:
        return None
    r = (future_price - start_price) / float(start_price)
    if r >= threshold:
        return "BUY"
    if r <= -threshold:
        return "SELL"
    return "HOLD"


def generate_actual_recommendation_labels(
    df: pd.DataFrame,
    price_col: str = "current_price",
    horizons: Optional[List[int]] = None,
    threshold: float = 0.02,
) -> pd.DataFrame:
    """
    For each row i and horizon h, compare price[i] vs price[i+h] to produce
    `actual_recommendation_t+{h}` ∈ {BUY,HOLD,SELL}.
    Assumes df is sorted by ascending date.
    """
    horizons = horizons or [1, 5, 21, 63]
    if price_col not in df.columns:
        raise KeyError(f"price_col '{price_col}' not in df")

    n = len(df)
    for h in horizons:
        out_col = f"actual_recommendation_t+{h}"
        df[out_col] = None
        for i in range(n - h):
            start_price = df.iloc[i][price_col]
            future_price = df.iloc[i + h][price_col]
            df.at[df.index[i], out_col] = get_actual_recommendation(
                start_price, future_price, threshold
            )
    return df


def compute_recommendation_accuracy(
    df: pd.DataFrame,
    horizons: Optional[List[int]] = None
) -> Dict[int, Optional[float]]:
    """
    Computes % of correct recommendations for each horizon.
    Expects columns: `model_recommendation_t+N` and `actual_recommendation_t+N`.
    """
    horizons = horizons or [1, 5, 21, 63]
    acc: Dict[int, Optional[float]] = {}
    for h in horizons:
        pred_col = f"model_recommendation_t+{h}"
        act_col  = f"actual_recommendation_t+{h}"
        if pred_col in df.columns and act_col in df.columns:
            mask = (~df[pred_col].isna()) & (~df[act_col].isna())
            total = int(mask.sum())
            if total > 0:
                correct = float((df.loc[mask, pred_col] == df.loc[mask, act_col]).mean())
                acc[h] = correct
            else:
                acc[h] = None
        else:
            acc[h] = None
    return acc


def calibration_summary(
    probabilities: np.ndarray,
    outcomes: np.ndarray,
    n_bins: int = 10
) -> Dict[str, Any]:
    """
    Optional: basic calibration metrics for direction probabilities.
    Returns {brier, bins, proportions}. If sklearn is unavailable, returns Nones.
    """
    if calibration_curve is None or brier_score_loss is None:
        return {"brier": None, "bins": None, "proportions": None}
    try:
        prob_true, prob_pred = calibration_curve(outcomes, probabilities, n_bins=n_bins, strategy="uniform")
        brier = brier_score_loss(outcomes, probabilities)
        return {"brier": float(brier), "bins": prob_pred.tolist(), "proportions": prob_true.tolist()}
    except Exception:
        return {"brier": None, "bins": None, "proportions": None}
