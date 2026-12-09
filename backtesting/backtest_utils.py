# backtesting/backtest_utils.py
import numpy as np
import pandas as pd
from sklearn.metrics import mean_squared_error, accuracy_score

def calc_rmse(y_true, y_pred):
    return np.sqrt(mean_squared_error(y_true, y_pred))

def calc_accuracy(y_true, y_pred):
    return accuracy_score(y_true, y_pred)

def calc_hit_rate(y_true, y_pred):
    """Percent of times the predicted direction matches actual direction."""
    return np.mean(np.array(y_true) == np.array(y_pred))

def calc_cumulative_returns(prices, signals):
    """
    Calculate cumulative returns given a series of prices and trading signals (1 for up, 0 for down).
    Assumes 'signals' are for the next day.
    """
    returns = []
    for i in range(1, len(prices)):
        # Simple strategy: if predicted UP, "buy", else "stay out"
        ret = ((prices[i] - prices[i-1]) / prices[i-1]) if signals[i-1] == 1 else 0
        returns.append(ret)
    return np.cumprod([1] + [1 + r for r in returns]) - 1

def calc_sharpe_ratio(returns, risk_free_rate=0.0):
    """Annualized Sharpe ratio. Assumes daily returns."""
    returns = np.array(returns)
    excess_ret = returns - risk_free_rate/252
    mean_ret = np.mean(excess_ret)
    std_ret = np.std(excess_ret)
    if std_ret == 0: return 0
    return (mean_ret * np.sqrt(252)) / std_ret

def calc_max_drawdown(cumulative_returns):
    """Maximum drawdown of cumulative returns array."""
    running_max = np.maximum.accumulate(cumulative_returns)
    drawdown = (running_max - cumulative_returns) / (running_max + 1e-9)
    return np.max(drawdown)

def summarize_financial_metrics(df, model_name):
    results = []
    for ticker in df['ticker'].unique():
        dft = df[df['ticker'] == ticker].sort_values("date")
        actual = dft['actual_close'].values
        pred = dft['pred_close'].values
        act_dir = dft['actual_direction'].values
        pred_dir = dft['pred_direction'].values
        # Financial metrics
        cumret = calc_cumulative_returns(actual, pred_dir)
        sharpe = calc_sharpe_ratio(np.diff(cumret, prepend=0))
        max_dd = calc_max_drawdown(cumret)
        hit = calc_hit_rate(act_dir, pred_dir)
        # ML metrics
        rmse = calc_rmse(actual, pred)
        acc = calc_accuracy(act_dir, pred_dir)
        results.append({
            'ticker': ticker, 'model': model_name, 'RMSE': rmse, 'Accuracy': acc,
            'Sharpe': sharpe, 'MaxDrawdown': max_dd, 'HitRate': hit,
            'CumulativeReturn': cumret[-1] if len(cumret) > 0 else 0
        })
    return pd.DataFrame(results)
def monitor_drift(pred_df, metric='RMSE', window=50, threshold=None):
    """
    Monitors rolling RMSE or accuracy for drift. Flags if metric exceeds threshold.
    Args:
        pred_df: DataFrame with columns ['actual_close', 'pred_close', 'actual_direction', 'pred_direction', 'date']
        metric: 'RMSE' or 'Accuracy'
        window: Rolling window size (e.g., 50 predictions)
        threshold: Value above (or below, for accuracy) which drift is flagged
    Returns:
        drift_points: List of (date, metric_value) where drift detected
    """
    drift_points = []
    rolling_vals = []
    vals = []
    for i in range(window, len(pred_df)):
        df_win = pred_df.iloc[i-window:i]
        if metric == 'RMSE':
            rmse = calc_rmse(df_win['actual_close'], df_win['pred_close'])
            rolling_vals.append(rmse)
            vals.append(rmse)
            if threshold and rmse > threshold:
                drift_points.append((pred_df['date'].iloc[i], rmse))
        elif metric == 'Accuracy':
            acc = calc_accuracy(df_win['actual_direction'], df_win['pred_direction'])
            rolling_vals.append(acc)
            vals.append(acc)
            if threshold and acc < threshold:
                drift_points.append((pred_df['date'].iloc[i], acc))
    return rolling_vals, drift_points

