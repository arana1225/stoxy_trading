#!/usr/bin/env python3
import os
import sys
import json
import numpy as np
import pandas as pd
import joblib
from typing import Union, Dict, Any
from keras.models import load_model

from core.config        import load_stocks_config
from core.logging_utils import setup_logging
from services.db.crud   import log_feedback_event

# Import shared Feast‐based fetcher
from feature_store.feast_client import fetch_stock_features

logger = setup_logging("stocks.predict_transformer")


def _ensure_dataframe(input_data: Union[str, pd.DataFrame]) -> pd.DataFrame:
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


def _get_model_registry(registry_file="model_registry.json") -> Dict[str, Any]:
    if os.path.exists(registry_file):
        try:
            with open(registry_file) as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Could not load registry {registry_file}: {e}")
    return {}


def predict_transformer(
    symbol: str,
    features_input: Union[str, pd.DataFrame] = None
) -> Union[Dict[str, Any], None]:
    """
    Generate Transformer predictions for a single stock ticker.
    Returns standardized dict with metadata and predictions.
    """
    cfg        = load_stocks_config()
    seq_len    = cfg["transformer_params"]["window_length"]
    price_col  = cfg["price_column"]
    dir_col    = cfg["direction_column"]
    horizons   = cfg["multi_horizon"]

    # Registry info
    registry = _get_model_registry()
    model_version = registry.get("transformer", {}).get("version")

    models_dir = os.path.join(cfg["output_dir"], "models")
    model_file = None
    for ext in (".keras", ".h5"):
        cand = os.path.join(models_dir, f"{symbol}_transformer_model{ext}")
        if os.path.exists(cand):
            model_file = cand
            break
    scaler_file   = os.path.join(models_dir, f"{symbol}_transformer_scaler.pkl")
    features_path = os.path.join(models_dir, f"{symbol}_transformer_features.npy")

    # Load feature columns
    feature_cols = None
    if os.path.exists(features_path):
        try:
            feature_cols = np.load(features_path, allow_pickle=True).tolist()
        except Exception as e:
            logger.warning(f"Could not load saved feature columns for '{symbol}': {e}")

    if not model_file or not os.path.exists(scaler_file):
        logger.error(f"Missing model or scaler for '{symbol}': {model_file}, {scaler_file}")
        return None

    try:
        model  = load_model(model_file)
        scaler = joblib.load(scaler_file)
        logger.info(f"Loaded Transformer model and scaler for '{symbol}'")
    except Exception as e:
        logger.error(f"Failed to load Transformer model/scaler for '{symbol}': {e}")
        return None

    # Load features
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
        logger.error(f"No feature data available for '{symbol}'")
        return None

    # Feature prep
    df = df.sort_values(cfg["date_column"]).dropna()
    drop_cols = {cfg["date_column"], price_col, dir_col}
    drop_cols |= {f"{price_col}_t+{h}" for h in horizons}

    if feature_cols:
        missing = set(feature_cols) - set(df.columns)
        if missing:
            logger.error(f"Missing feature columns at predict: {missing}")
            return None
        X_raw = df[feature_cols].values
    else:
        feature_cols = [c for c in df.columns if c not in drop_cols and df[c].dtype in [np.float64, np.int64, np.float32, np.int32]]
        X_raw = df[feature_cols].values

    try:
        X_scaled = scaler.transform(X_raw)
    except Exception as e:
        logger.error(f"Failed to scale features for '{symbol}': {e}")
        return None

    if len(X_scaled) < seq_len:
        logger.error(f"Not enough data for Transformer prediction for '{symbol}': have {len(X_scaled)}, need {seq_len}")
        return None

    X_window = np.expand_dims(X_scaled[-seq_len:], axis=0)

    try:
        outputs = model.predict(X_window)
        if isinstance(outputs, list):
            if len(outputs) == 3:
                close_pred, dir_pred, multi_pred = outputs
            elif len(outputs) == 2:
                close_pred, dir_pred = outputs
                multi_pred = None
            else:
                logger.error(f"Unexpected number of outputs from Transformer model: {len(outputs)}")
                return None
        else:
            logger.error(f"Model outputs not in list/tuple: {type(outputs)}")
            return None

        cp = float(close_pred[0][0])
        dp = float(dir_pred[0][0])
        direction = "UP" if dp >= 0.5 else "DOWN"
        confidence = float(dp)

        result = {
            "symbol": symbol,
            "model_type": "transformer",
            "model_version": model_version,
            "next_day_close": cp,
            "direction": direction,
            "confidence_score": confidence
        }
        if multi_pred is not None and len(horizons) > 1:
            multi_days = {f"{h}d": float(multi_pred[0][i]) for i, h in enumerate(horizons[1:])}
            result["multi_day_close"] = multi_days

        logger.info(f"Transformer prediction for '{symbol}': {result}")

        try:
            event = {
                "user_id": None,
                "symbol": symbol,
                "model": "transformer",
                "model_version": model_version,
                "horizon_days": 1,
                "predicted_direction": result.get("direction"),
                "predicted_price": result.get("next_day_close"),
                "confidence": result.get("confidence_score"),
                "profile": None,
                "source": "predict_transformer",
                "notes": str(result.get("multi_day_close") or {})
            }
            log_feedback_event(event)
        except Exception as _e:
            logger.debug("feedback logging skipped for %s: %s", symbol, _e)

        return result

    except Exception as e:
        logger.error(f"Error during Transformer predict for '{symbol}': {e}")
        return None


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print("Usage: python predict_transformer.py <symbol> [<features_path>]")
        sys.exit(1)
    sym = sys.argv[1]
    feat = sys.argv[2] if len(sys.argv) == 3 else None
    pred = predict_transformer(sym, feat)
    if pred:
        print(pred)
    else:
        print("❌ Prediction failed.")
