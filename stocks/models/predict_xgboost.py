#!/usr/bin/env python3
import os
import sys
import pandas as pd
import joblib
import numpy as np
from typing import Union, Dict, Any

from core.config        import load_stocks_config
from core.logging_utils import setup_logging

# Import shared Feast‐based fetcher
from feature_store.feast_client import fetch_stock_features

logger = setup_logging("stocks.predict_xgb")

def _ensure_dataframe(input_data: Union[str, pd.DataFrame]) -> pd.DataFrame:
    """
    Accept a Pandas DataFrame or path to Parquet/CSV. Return DataFrame.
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

def _load_feature_list(models_dir, symbol):
    features_path = os.path.join(models_dir, f"{symbol}_xgb_features.npy")
    if os.path.exists(features_path):
        try:
            feature_list = np.load(features_path, allow_pickle=True).tolist()
            return feature_list
        except Exception as e:
            logger.error(f"Failed to load feature list from {features_path}: {e}")
    return None

def predict_xgboost(
    symbol: str,
    features_input: Union[str, pd.DataFrame] = None
) -> Dict[str, Any]:
    """
    Predicts next-day direction, close, and ALL available multi-day closes for a stock.
    Returns:
        {
            'direction': ...,
            'confidence_score': ...,
            'next_day_close': ...,
            'multi_day_close': {'1d': ..., '5d': ..., ...},
            'price_range': {'high': ..., 'low': ...}
        }
    """
    cfg        = load_stocks_config()
    models_dir = os.path.join(cfg["output_dir"], "models")
    encoder_file = cfg.get("ticker_encoder_file", "ticker_encoder.pkl")
    
    # Load features: use Feast if not provided
    if features_input is None:
        logger.info(f"No features_input provided—fetching via Feast for {symbol}")
        try:
            df = fetch_stock_features(symbol)
        except Exception as e:
            logger.error(f"Failed to fetch features for '{symbol}': {e}")
            return {}
    else:
        try:
            df = _ensure_dataframe(features_input)
        except Exception as e:
            logger.error(f"Failed to load features for '{symbol}': {e}")
            return {}

    if df.empty:
        logger.error(f"No feature data for prediction of '{symbol}'")
        return {}

    # Optionally encode ticker
    enc_path = os.path.join(models_dir, encoder_file)
    if cfg.get("ticker_column") in df.columns and os.path.exists(enc_path):
        try:
            encoder = joblib.load(enc_path)
            df[cfg["ticker_column"]] = encoder.transform(df[cfg["ticker_column"]])
        except Exception as e:
            logger.warning(f"Ticker encoding failed for '{symbol}': {e}")

    result: Dict[str, Any] = {}

    # --- Build model file list dynamically ---
    all_files = os.listdir(models_dir)
    model_files = [f for f in all_files if f.endswith(f"_{symbol}.pkl")]

    # Load saved feature list for this symbol (if exists)
    feature_list = _load_feature_list(models_dir, symbol)

    # Always try direction classifier
    dir_fname = f"xgb_direction_classifier_{symbol}.pkl"
    dir_fpath = os.path.join(models_dir, dir_fname)
    if os.path.exists(dir_fpath):
        try:
            loaded = joblib.load(dir_fpath)
            if isinstance(loaded, dict) and "model" in loaded and "features" in loaded:
                model = loaded["model"]
                features = loaded["features"]
                X = df[features].values
            elif feature_list:
                model = loaded
                X = df[feature_list].values
            else:
                model = loaded
                X = df.values
            prob = model.predict_proba(X)[:, 1][0]
            result["direction"] = "UP" if prob >= 0.5 else "DOWN"
            result["confidence_score"] = float(prob)
            logger.info(f"XGB 'direction' prediction done for '{symbol}'")
        except Exception as e:
            logger.error(f"Error predicting 'direction' for '{symbol}': {e}")

    # Collect all close regressors for all horizons
    multi_day_close = {}
    for fname in model_files:
        if fname.startswith("xgb_close_regressor_t+"):
            # Example: xgb_close_regressor_t+5_TCS.pkl
            try:
                horizon = fname.split("_t+")[1].split("_")[0]
                model_path = os.path.join(models_dir, fname)
                loaded = joblib.load(model_path)
                if isinstance(loaded, dict) and "model" in loaded and "features" in loaded:
                    model = loaded["model"]
                    features = loaded["features"]
                    X = df[features].values
                elif feature_list:
                    model = loaded
                    X = df[feature_list].values
                else:
                    model = loaded
                    X = df.values
                pred = model.predict(X)[0]
                multi_day_close[f"{horizon}d"] = float(pred)
                # For next-day, also set as legacy 'next_day_close'
                if horizon == "1":
                    result["next_day_close"] = float(pred)
                logger.info(f"XGB close t+{horizon} prediction done for '{symbol}'")
            except Exception as e:
                logger.error(f"Error predicting close for horizon '{fname}': {e}")

    if multi_day_close:
        result["multi_day_close"] = multi_day_close

    # Optionally, add High/Low predictions if trained
    for rng in ("High_t+1", "Low_t+1"):
        fname = f"xgb_{rng}_{symbol}.pkl"
        fpath = os.path.join(models_dir, fname)
        if os.path.exists(fpath):
            try:
                loaded = joblib.load(fpath)
                if isinstance(loaded, dict) and "model" in loaded and "features" in loaded:
                    model = loaded["model"]
                    features = loaded["features"]
                    X = df[features].values
                elif feature_list:
                    model = loaded
                    X = df[feature_list].values
                else:
                    model = loaded
                    X = df.values
                pred = model.predict(X)[0]
                pr = result.setdefault("price_range", {})
                pr["high" if "High" in rng else "low"] = float(pred)
                logger.info(f"XGB '{rng}' prediction done for '{symbol}'")
            except Exception as e:
                logger.error(f"Error predicting '{rng}' for '{symbol}': {e}")

    logger.info(f"XGBoost prediction for '{symbol}': {result}")
    return result

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print("Usage: python predict_xgboost.py <symbol> [<features_path>]")
        sys.exit(1)
    sym = sys.argv[1]
    feat = sys.argv[2] if len(sys.argv) == 3 else None
    pred = predict_xgboost(sym, feat)
    if pred:
        print(pred)
    else:
        print("❌ Prediction failed.")
