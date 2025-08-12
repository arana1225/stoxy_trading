import os
import pandas as pd
import xgboost as xgb
from sklearn.model_selection import TimeSeriesSplit
import logging
# import mlflow  # Uncomment if using MLflow

tickers_df = pd.read_csv("../config/tickers.csv")
tickers = tickers_df['ticker'].tolist()
features_dir = "../data/model_ready/"
log_dir = "../logs"
os.makedirs(log_dir, exist_ok=True)
logging.basicConfig(
    filename=os.path.join(log_dir, "training.log"),
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

def train_ticker(ticker):
    file = os.path.join(features_dir, f"{ticker}_features.parquet")
    if not os.path.isfile(file):
        logging.warning(f"{ticker}: No features file found, skipping.")
        return
    df = pd.read_parquet(file)
    if 'Close' not in df.columns:
        logging.warning(f"{ticker}: 'Close' not in columns.")
        return
    X = df.drop(columns=['Close', 'Date', 'Ticker'], errors="ignore")
    y = df['Close']
    tscv = TimeSeriesSplit(n_splits=5)
    results = []
    for fold, (train_idx, test_idx) in enumerate(tscv.split(X)):
        X_train, X_test = X.iloc[train_idx], X.iloc[test_idx]
        y_train, y_test = y.iloc[train_idx], y.iloc[test_idx]
        model = xgb.XGBRegressor()
        model.fit(X_train, y_train, early_stopping_rounds=10, eval_set=[(X_test, y_test)], verbose=False)
        preds = model.predict(X_test)
        rmse = ((preds - y_test)**2).mean()**0.5
        # Feature importances
        importances = model.feature_importances_
        imp_features = [col for i, col in enumerate(X.columns) if importances[i] > 0.01]
        logging.info(f"{ticker}: Fold {fold} RMSE: {rmse:.4f}, Top features: {imp_features}")
        results.append(rmse)
        # Experiment logging example
        # mlflow.start_run()
        # mlflow.log_param("ticker", ticker)
        # mlflow.log_metric("rmse", rmse)
        # mlflow.end_run()
    avg_rmse = sum(results)/len(results) if results else None
    logging.info(f"{ticker}: Avg RMSE over folds: {avg_rmse}")

for ticker in tickers:
    train_ticker(ticker)
