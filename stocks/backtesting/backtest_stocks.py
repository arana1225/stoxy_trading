#!/usr/bin/env python3
# File: stocks/backtesting/backtest_stocks.py

import os
import pandas as pd
from typing import Tuple

from stocks.models.predict_xgboost import predict_xgboost
from stocks.models.predict_lstm import predict_lstm

from stocks.backtesting.backtest_utils import summarize_financial_metrics, monitor_drift
from stocks.models.interpretation import recommendation, get_actual_recommendation  # <-- Ensure these exist!
from core.config import load_stocks_config
from core.logging_utils import setup_logging
from core.data_utils import load_parquet_with_sentiment
from core.market_live_data import get_actual_prices
logger = setup_logging("stocks.backtest")


# Helper: Generate actual recommendation for all rows, for each period

def generate_actual_recommendation_labels(
    df, symbol_col="symbol", date_col="date", price_col="current_price",
    horizons=[1, 5, 21, 63], threshold=0.02, data_source=None
):
    """
    Add actual recommendation labels (Buy/Hold/Sell) for each prediction horizon.
    Args:
      df         : DataFrame with at least [symbol_col, date_col, price_col].
      symbol_col : Name of the column with ticker symbols.
      date_col   : Name of the column with dates.
      price_col  : Name of the column with current prices.
      horizons   : List of int days (periods) to generate labels for.
      threshold  : Percent threshold for recommendation (e.g., 0.02 for 2%).
      data_source: DataFrame with [date, price_col] columns for price lookup. If None, use df.
    Returns:
      DataFrame with new columns actual_recommendation_t+{h}.
    """
    # Use passed data_source for true prices, else fallback to input df
    actuals_df = data_source if data_source is not None else df

    for h in horizons:
        rec_col = f"actual_recommendation_t+{h}"
        df[rec_col] = None
        for i, row in df.iterrows():
            symbol = row[symbol_col] if symbol_col in row else None
            past_price = row[price_col]
            this_date = row[date_col]
            # Fetch the actual realized price at +h days
            future_price = get_actual_prices(
                symbol=symbol,
                date=this_date,
                horizon_days=h,
                price_col=price_col,
                data_source=actuals_df
            )
            if past_price is not None and future_price is not None:
                df.at[i, rec_col] = get_actual_recommendation(
                    past_price, future_price, threshold
                )
            else:
                df.at[i, rec_col] = None
    return df



def compute_recommendation_accuracy(df, horizons=[1, 5, 21, 63]):
    acc = {}
    for h in horizons:
        model_col = f"rec_{h}d"
        actual_col = f"actual_recommendation_t+{h}"
        total = (~df[model_col].isna() & ~df[actual_col].isna()).sum()
        if total > 0:
            correct = (df[model_col] == df[actual_col]).sum() / total
            acc[f"rec_accuracy_{h}d"] = correct
            print(f"Recommendation accuracy for {h}d: {correct:.2%}")
        else:
            acc[f"rec_accuracy_{h}d"] = None
    return acc


def backtest_stock(
    symbol: str,
    features_path: str,
    results_dir: str,
    cfg: dict
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Backtest XGBoost and LSTM models for a single stock.
    Returns raw prediction DataFrames: (xgb_df, lstm_df).
    """
    if not os.path.exists(features_path):
        logger.warning(f"No feature file for {symbol}: {features_path}")
        return pd.DataFrame(), pd.DataFrame()

    df = pd.read_parquet(features_path).dropna().sort_values(cfg["date_column"])
    test_rows = cfg.get("test_rows", 200)
    seq_len = cfg.get("lstm_window_length", cfg.get('window_length', 60))
    horizons = cfg.get("multi_horizon", [1, 5, 21, 63])
    rec_threshold = cfg.get("recommendation_threshold", 0.02)

    if df.shape[0] < max(test_rows, seq_len + max(horizons)):
        logger.warning(
            f"Not enough rows for backtest {symbol}: have {df.shape[0]}, need at least {max(test_rows, seq_len+max(horizons))}"
        )
        return pd.DataFrame(), pd.DataFrame()

    test_df = df.tail(test_rows)
    xgb_results, lstm_results = [], []

    # --- XGBoost predictions ---
    for idx, row in test_df.iterrows():
        current_price = row[cfg['price_column']]
        preds = predict_xgboost(symbol, row.to_frame().T)
        result = {
            'date': row[cfg['date_column']],
            'symbol': symbol,
            'current_price': current_price
        }
        # Add predictions and recommendations for all periods
        for period in horizons:
            pred_key = f'close_t+{period}'
            rec_key = f'rec_{period}d'
            result[f'pred_{period}d'] = preds.get(pred_key)
            result[rec_key] = recommendation(
                            predictions=preds,
                            current_price=current_price,
                         period_days=period
)

            
        xgb_results.append(result)

    # --- LSTM predictions ---
    for i in range(seq_len, len(test_df) - max(horizons)):
        window_df = test_df.iloc[i-seq_len:i]
        preds = predict_lstm(symbol, window_df)
        row = test_df.iloc[i]
        current_price = row[cfg['price_column']]
        result = {
            'date': row[cfg['date_column']],
            'symbol': symbol,
            'current_price': current_price
        }
        for period in horizons:
            pred_key = f'close_t+{period}'
            rec_key = f'rec_{period}d'
            result[f'pred_{period}d'] = preds.get(pred_key)
            result[rec_key] = recommendation(
                              predictions=preds,
                              current_price=current_price,
                              period_days=period
)

        lstm_results.append(result)

    # --- Convert to DataFrames ---
    xgb_df = pd.DataFrame(xgb_results)
    lstm_df = pd.DataFrame(lstm_results)

    os.makedirs(results_dir, exist_ok=True)

    # --- Generate actual recommendation columns ---
    xgb_df = generate_actual_recommendation_labels(xgb_df, price_col="current_price", horizons=horizons, threshold=rec_threshold)
    lstm_df = generate_actual_recommendation_labels(lstm_df, price_col="current_price", horizons=horizons, threshold=rec_threshold)

    # --- Compute rec accuracy ---
    rec_acc_xgb = compute_recommendation_accuracy(xgb_df, horizons)
    rec_acc_lstm = compute_recommendation_accuracy(lstm_df, horizons)

    # --- Save rec accuracy ---
    pd.DataFrame([rec_acc_xgb]).to_csv(os.path.join(results_dir, f"{symbol}_xgb_rec_accuracy.csv"), index=False)
    pd.DataFrame([rec_acc_lstm]).to_csv(os.path.join(results_dir, f"{symbol}_lstm_rec_accuracy.csv"), index=False)

    # --- Save raw predictions ---
    xgb_path = os.path.join(results_dir, f"{symbol}_xgb_predictions.csv")
    lstm_path = os.path.join(results_dir, f"{symbol}_lstm_predictions.csv")
    xgb_df.to_csv(xgb_path, index=False)
    lstm_df.to_csv(lstm_path, index=False)
    logger.info(f"Saved prediction CSVs for {symbol}")

    # --- Metrics, drift etc as before ---
    metrics_xgb = summarize_financial_metrics(xgb_df, model_name="XGBoost")
    metrics_lstm = summarize_financial_metrics(lstm_df, model_name="LSTM")
    metrics_df = pd.concat([metrics_xgb, metrics_lstm], ignore_index=True)
    metrics_path = os.path.join(results_dir, f"{symbol}_metrics_report.csv")
    metrics_df.to_csv(metrics_path, index=False)
    logger.info(f"Saved metrics report for {symbol} → {metrics_path}")

    drift_window = cfg.get('drift_window', 50)
    drift_threshold = cfg.get('drift_threshold', 0.1)
    drift_xgb = monitor_drift(xgb_df, metric='RMSE', window=drift_window, threshold=drift_threshold)
    drift_acc = monitor_drift(xgb_df, metric='Accuracy', window=drift_window, threshold=drift_threshold)

    drift_log = os.path.join(results_dir, f"{symbol}_drift_log.txt")
    with open(drift_log, 'w') as f:
        for dt, val in drift_xgb:
            f.write(f"RMSE drift at {dt}: {val:.4f}\n")
        for dt, val in drift_acc:
            f.write(f"Accuracy drift at {dt}: {val:.4f}\n")
    logger.info(f"Saved drift log for {symbol} → {drift_log}")

    return xgb_df, lstm_df


def batch_backtest():
    cfg = load_stocks_config()
    base_dir = cfg['output_dir']
    feat_dir = os.path.join(base_dir, 'features')
    results_dir = os.path.join(base_dir, 'backtests', 'results')

    for symbol in cfg.get('underlyings', []):
        try:
            df = load_parquet_with_sentiment(cfg, symbol)
            feat_path = os.path.join(feat_dir, os.path.basename(df.attrs.get('filepath', f"{symbol}_features.parquet")))
        except Exception:
            feat_path = os.path.join(feat_dir, f"{symbol}_features.parquet")
        backtest_stock(symbol, feat_path, results_dir, cfg)


if __name__ == '__main__':
    batch_backtest()
