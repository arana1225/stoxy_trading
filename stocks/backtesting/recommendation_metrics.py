"""
Recommendation accuracy metrics per horizon.
Expects columns:
  - model_recommendation_t+{h} (Buy/Hold/Sell)
  - actual_recommendation_t+{h} (Buy/Hold/Sell)
Optional for direction calibration:
  - confidence_score (0..1)
  - actual_direction (0/1)
"""

from __future__ import annotations
from typing import Dict, List, Tuple
import numpy as np
import pandas as pd


def recommendation_accuracy_by_horizon(
    df: pd.DataFrame,
    horizons: List[int],
    model_prefix: str = "model_recommendation_t+",
    actual_prefix: str = "actual_recommendation_t+",
) -> pd.DataFrame:
    """
    Returns a DataFrame with columns: horizon, total, correct, accuracy
    """
    rows = []
    for h in horizons:
        pred_col = f"{model_prefix}{h}"
        act_col = f"{actual_prefix}{h}"
        if pred_col not in df.columns or act_col not in df.columns:
            rows.append({"horizon": h, "total": 0, "correct": 0, "accuracy": np.nan})
            continue
        m = df[pred_col].notna() & df[act_col].notna()
        total = int(m.sum())
        if total == 0:
            rows.append({"horizon": h, "total": 0, "correct": 0, "accuracy": np.nan})
            continue
        correct = int((df.loc[m, pred_col] == df.loc[m, act_col]).sum())
        rows.append(
            {
                "horizon": h,
                "total": total,
                "correct": correct,
                "accuracy": correct / total if total else np.nan,
            }
        )
    return pd.DataFrame(rows)


def direction_calibration_inputs(
    df: pd.DataFrame,
    prob_col: str = "confidence_score",
    actual_col: str = "actual_direction",
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Extracts probabilities and labels if present; returns empty arrays otherwise.
    """
    if prob_col in df.columns and actual_col in df.columns:
        p = df[prob_col].astype(float).to_numpy()
        y = df[actual_col].astype(float).to_numpy()
        return p, y
    return np.array([]), np.array([])
