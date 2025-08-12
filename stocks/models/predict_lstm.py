#!/usr/bin/env python3
# File: stocks/models/predict_lstm.py

import os
import sys
import numpy as np
import pandas as pd
import joblib
from typing import Union, Dict, Any
from keras.models import load_model

from core.config        import load_stocks_config
from core.logging_utils import setup_logging

# Import shared Feast-based fetcher
from feature_store.feast_client import fetch_stock_features

logger = setup_logging("stocks.predict_lstm")

def _ensure_dataframe(input_data: Union[str, pd.DataFrame]) -> pd.DataFrame:
    """
    Accepts either a DataFrame, or a path to Parquet/CSV, and loads as DataFrame.
    """
    if isinstance(input_data, pd.DataFrame):
        return input_data.copy()
    if isinstance(input_data, str) and os.path.exists(input_data):
        try:
            return pd.read_parquet(input_data)
        except Exception:
            try:
                return pd.read_csv(input_data)
            except Exception as e:
                logger.error(f"Failed to read features from '{input_data}': {e}")
    raise FileNotFoundError(f"Cannot load features from '{input_data}'")

def predict_lstm(
    symbol: str,
    features_input: Union[str, pd.DataFrame] = None
) -> Union[Dict[str, Any], None]:
    """
    Generate multi-horizon LSTM predictions for a single stock.
    Returns:
      {
        "next_day_close": float,
        "direction": "UP"/"DOWN",
        "confidence_score": float,
        "multi_day_close": { "5d": float, "21d": float, ... }
      }
      or None on error.
    """
    cfg         = load_stocks_config()
    seq_len     = cfg["lstm_params"]["window_length"]
    price_col   = cfg["price_column"]
    dir_col     = cfg["direction_column"]
    horizons    = cfg["multi_horizon"]  # e.g. [1, 5, 21, 63]

    # Paths
    models_dir   = os.path.join(cfg["output_dir"], "models")
    model_file   = os.path.join(models_dir, f"{symbol}_lstm_model.keras")
    scaler_file  = os.path.join(models_dir, f"{symbol}_lstm_scaler.save")
    features_npy = os.path.join(models_dir, f"{symbol}_lstm_features.npy")

    # Validate files
    if not (os.path.exists(model_file) and os.path.exists(scaler_file) and os.path.exists(features_npy)):
        logger.error(f"Missing model, scaler, or feature list for '{symbol}':\n  {model_file}\n  {scaler_file}\n  {features_npy}")
        return None

    # Load model, scaler, and feature list
    try:
        model = load_model(model_file)
        scaler = joblib.load(scaler_file)
        feature_cols = np.load(features_npy, allow_pickle=True).tolist()
        logger.info(f"Loaded LSTM model, scaler, and features for '{symbol}'")
    except Exception as e:
        logger.error(f"Failed to load model/scaler/features for '{symbol}': {e}")
        return None

    # Load features: use Feast if not provided
    if features_input is None:
        logger.info(f"No features_input provided—fetching via Feast for {symbol}")
        try:
            df = fetch_stock_features(symbol)
        except Exception as e:
            logger.error(f"Failed to fetch features for '{symbol}': {e}")
            return None
    else:
        try:
            df = _ensure_dataframe(features_input)
        except Exception as e:
            logger.error(f"Failed to load features for '{symbol}': {e}")
            return None

    if df is None or df.empty:
        logger.error(f"No feature data for prediction of '{symbol}'")
        return None

    # Ensure enough rows
    if df.shape[0] < seq_len:
        logger.error(f"Not enough rows for LSTM prediction for '{symbol}': have {df.shape[0]}, need {seq_len}")
        return None

    # Defensive: Are all features present in input?
    missing = [col for col in feature_cols if col not in df.columns]
    if missing:
        logger.error(f"LSTM missing input features for '{symbol}': {missing}")
        return None

    # Select and order features as per training
    X = df[feature_cols].values
    X = scaler.transform(X)
    X_window = np.expand_dims(X[-seq_len:], axis=0)  # shape=(1, seq_len, n_feats)

    # Predict
    try:
        close_pred, dir_pred, multi_pred = model.predict(X_window)
        cp = float(close_pred[0][0])
        dp = float(dir_pred[0][0])
        direction = "UP" if dp >= 0.5 else "DOWN"
        confidence = float(dp)
        # Multi-horizon predictions (excluding 1d)
        multi_days = {
            f"{h}d": float(multi_pred[0][i])
            for i, h in enumerate(horizons[1:])
        }

        result = {
            "next_day_close": cp,
            "direction": direction,
            "confidence_score": confidence,
            "multi_day_close": multi_days
        }
        logger.info(f"LSTM prediction for '{symbol}': {result}")
        return result

    except Exception as e:
        logger.error(f"Error during LSTM predict for '{symbol}': {e}")
        return None


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print("Usage: python predict_lstm.py <symbol> [<features_path>]")
        sys.exit(1)
    sym = sys.argv[1]
    feat = sys.argv[2] if len(sys.argv) == 3 else None
    pred = predict_lstm(sym, feat)
    if pred:
        print(pred)
    else:
        print("❌ Prediction failed.")
