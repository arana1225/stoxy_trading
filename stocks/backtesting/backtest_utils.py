import pandas as pd
import numpy as np
from typing import List, Tuple, Any, Optional

def summarize_financial_metrics(
    df: pd.DataFrame,
    model_name: str,
    periods: Optional[List[int]] = None
) -> pd.DataFrame:
    """
    Summarize Sharpe, Drawdown, Hit Rate, Cumulative Return, and Recommendation Accuracy
    for multiple horizons. Expects columns like:
      - 'strategy_return_t+1', 'pred_direction_t+1', 'actual_direction_t+1'
      - 'recommendation_t+1', 'actual_recommendation_t+1'
    """
    if periods is None:
        # Auto-detect from columns
        periods = []
        for col in df.columns:
            if col.startswith("pred_direction_t+"):
                try:
                    p = int(col.split("+")[1])
                    periods.append(p)
                except Exception:
                    continue
        periods = sorted(list(set(periods)))

    results = []
    for period in periods:
        suffix = f"_t+{period}"
        strat_col = f"strategy_return{suffix}"
        pred_col = f"pred_direction{suffix}"
        actual_col = f"actual_direction{suffix}"
        rec_col = f"recommendation{suffix}"
        actual_rec_col = f"actual_recommendation{suffix}"

        # Skip period if required columns missing
        if strat_col not in df or pred_col not in df or actual_col not in df:
            continue

        # Sharpe/Return/Drawdown
        cumulative_return = df[strat_col].sum()
        mean_ret = df[strat_col].mean()
        std_ret = df[strat_col].std()
        sharpe = (mean_ret / std_ret) * np.sqrt(252) if std_ret else np.nan
        cum = df[strat_col].cumsum()
        drawdown = (cum - cum.cummax()).min()
        hit_rate = (df[pred_col] == df[actual_col]).mean()

        # Recommendation accuracy
        rec_acc = np.nan
        if rec_col in df and actual_rec_col in df:
            # If recommendation columns are present, compute accuracy
            rec_acc = (df[rec_col] == df[actual_rec_col]).mean()

        results.append({
            "model": model_name,
            "period": period,
            "cumulative_return": cumulative_return,
            "sharpe_ratio": sharpe,
            "max_drawdown": drawdown,
            "hit_rate": hit_rate,
            "recommendation_accuracy": rec_acc
        })
    return pd.DataFrame(results)
