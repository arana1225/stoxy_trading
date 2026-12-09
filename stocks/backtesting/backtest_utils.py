import pandas as pd
import numpy as np
from typing import List, Tuple, Any, Dict, Optional
try:
    from sklearn.calibration import calibration_curve
    from sklearn.metrics import brier_score_loss
except Exception:
    calibration_curve = None
    brier_score_loss = None

def summarize_financial_metrics(df: pd.DataFrame, model_name: str) -> pd.DataFrame:
    """
    Calculate Sharpe Ratio, Max Drawdown, Hit Rate, and Cumulative Return.
    Expects df with columns: "strategy_return", "pred_direction", "actual_direction".
    """
    cumulative_return = df["strategy_return"].sum() if "strategy_return" in df else np.nan
    mean_ret = df["strategy_return"].mean() if "strategy_return" in df else np.nan
    std_ret  = df["strategy_return"].std()  if "strategy_return" in df else np.nan
    sharpe = (mean_ret / std_ret) * np.sqrt(252) if (std_ret and pd.notnull(std_ret) and std_ret != 0) else np.nan
    cum = df["strategy_return"].cumsum() if "strategy_return" in df else pd.Series(dtype=float)
    drawdown = (cum - cum.cummax()).min() if not cum.empty else np.nan
    hit_rate = (df["pred_direction"] == df["actual_direction"]).mean() if set(["pred_direction","actual_direction"]).issubset(df.columns) else np.nan
    return pd.DataFrame([{
        "model": model_name,
        "cumulative_return": cumulative_return,
        "sharpe_ratio": sharpe,
        "max_drawdown": drawdown,
        "hit_rate": hit_rate
    }])

def monitor_drift(
    df: pd.DataFrame,
    metric: str,
    window: int,
    threshold: float
) -> List[Tuple[Any, float]]:
    """
    Monitor rolling metric (RMSE or Accuracy) and flag when it exceeds threshold.
    Returns list of (timestamp, metric_value) for drift points.
    """
    drift_points = []
    if metric.lower() == "rmse" and set(["pred_close","actual_close"]).issubset(df.columns):
        errors = (df["pred_close"] - df["actual_close"]) ** 2
        rmse = np.sqrt(errors.rolling(window).mean())
        for ts, val in rmse.items():
            if pd.notnull(val) and val > threshold:
                drift_points.append((ts, float(val)))
    elif metric.lower() == "accuracy" and set(["pred_direction","actual_direction"]).issubset(df.columns):
        acc = (df["pred_direction"] == df["actual_direction"]).rolling(window).mean()
        for ts, val in acc.items():
            if pd.notnull(val) and val < threshold:
                drift_points.append((ts, float(val)))
    return drift_points

def compute_recommendation_accuracy(df: pd.DataFrame, horizons: Optional[List[int]] = None) -> Dict[int, Optional[float]]:
    """
    Computes % of correct recommendations for each horizon.
    Expects columns: model_recommendation_t+N and actual_recommendation_t+N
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

def calibration_summary(probabilities: np.ndarray, outcomes: np.ndarray, n_bins: int = 10) -> Dict[str, Any]:
    """
    Optional: return basic calibration metrics for direction probabilities.
    """
    if calibration_curve is None or brier_score_loss is None:
        return {"brier": None, "bins": None, "proportions": None}
    try:
        prob_true, prob_pred = calibration_curve(outcomes, probabilities, n_bins=n_bins, strategy="uniform")
        brier = brier_score_loss(outcomes, probabilities)
        return {"brier": float(brier), "bins": prob_pred.tolist(), "proportions": prob_true.tolist()}
    except Exception:
        return {"brier": None, "bins": None, "proportions": None}
