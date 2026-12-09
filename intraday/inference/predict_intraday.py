#!/usr/bin/env python3
import os
import argparse
import datetime

import pandas as pd
import numpy as np
import joblib
from tensorflow.keras.models import load_model

from core.config        import load_intraday_config
from core.logging_utils import setup_logging

# Import shared Feast-based fetcher for intraday
from feature_store.feast_client import fetch_intraday_features


def _load_local_features(symbol: str, features_dir: str) -> pd.DataFrame:
    """
    Load features from local Parquet file: {symbol}_features.parquet
    """
    path = os.path.join(features_dir, f"{symbol}_features.parquet")
    if not os.path.exists(path):
        raise FileNotFoundError(f"No feature file for {symbol} at {path}")
    df = pd.read_parquet(path)
    if df.empty:
        raise ValueError(f"Empty feature DataFrame for {symbol}")
    return df


def predict_xgboost(symbol: str, X_last: pd.DataFrame, model_dir: str) -> Dict[str, Any]:
    model_path = os.path.join(model_dir, f"{symbol}_xgboost_model.pkl")
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"XGBoost model not found for {symbol} at {model_path}")
    model = joblib.load(model_path)
    prob_up = model.predict_proba(X_last)[0, 1]
    cls     = model.predict(X_last)[0]
    return {"symbol": symbol, "model": "xgboost", "prob_up": float(prob_up), "pred": int(cls)}


def predict_lstm(symbol: str, X_window: np.ndarray, model_dir: str) -> Dict[str, Any]:
    model_path = os.path.join(model_dir, f"{symbol}_lstm_model.h5")
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"LSTM model not found for {symbol} at {model_path}")
    model = load_model(model_path)
    # model.predict returns [close_pred, dir_pred, multi_pred]
    pred_outputs = model.predict(X_window)
    prob_up = pred_outputs[1][0][0]
    cls     = int(prob_up > 0.5)
    return {"symbol": symbol, "model": "lstm", "prob_up": float(prob_up), "pred": cls}


def batch_predict(model_type: str):
    cfg            = load_intraday_config()
    base_dir       = cfg["output_dir"]
    features_dir   = os.path.join(base_dir, "features")
    model_dir      = os.path.join(base_dir, "models", model_type)
    predictions_dir= os.path.join(base_dir, "predictions")
    os.makedirs(predictions_dir, exist_ok=True)

    logger = setup_logging(
        f"intraday.predict_{model_type}",
        log_file=os.path.join(base_dir, "logs", f"predict_{model_type}.log")
    )

    tickers = cfg.get("underlyings", [])
    results = []

    for symbol in tickers:
        try:
            # 1) Fetch features: try Feast first, fallback to local
            try:
                df = fetch_intraday_features(symbol)
                logger.info(f"Fetched intraday features via Feast for {symbol}")
            except Exception:
                df = _load_local_features(symbol, features_dir)
                logger.info(f"Loaded intraday features locally for {symbol}")

            # 2) Prepare feature matrix
            drop_cols = [cfg["date_column"], cfg.get("ticker_column", "ticker")]
            X = df.drop(columns=[c for c in drop_cols if c in df.columns])

            # 3) Predict
            if model_type == "xgboost":
                X_last = X.iloc[[-1]]
                res = predict_xgboost(symbol, X_last, model_dir)
            else:  # lstm
                seq_len = cfg["lstm_params"]["window_length"]
                if len(X) < seq_len:
                    raise ValueError(f"Not enough data ({len(X)}) for LSTM window {seq_len}")
                arr = X.values
                X_window = np.expand_dims(arr[-seq_len:], axis=0)
                res = predict_lstm(symbol, X_window, model_dir)

            results.append(res)
            logger.info(f"{symbol}: {model_type} → prob_up={res['prob_up']:.4f}, pred={res['pred']}")

        except Exception as e:
            logger.error(f"{symbol}: prediction failed: {e}")

    if not results:
        logger.warning("No predictions generated.")
        return

    result_df = pd.DataFrame(results)
    timestamp = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    out_path = os.path.join(predictions_dir, f"{model_type}_predictions_{timestamp}.parquet")
    result_df.to_parquet(out_path, index=False)
    logger.info(f"Saved predictions to {out_path}")
    print(f"✅ Predictions saved to {out_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Batch-predict intraday direction")
    parser.add_argument(
        "--model",
        choices=["xgboost", "lstm"],
        required=True,
        help="Which model type to use"
    )
    args = parser.parse_args()
    batch_predict(args.model)
