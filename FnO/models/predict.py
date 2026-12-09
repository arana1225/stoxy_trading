#!/usr/bin/env python3
import os
import sys
import pandas as pd
import xgboost as xgb
import joblib
from typing import Union

from core.logging_utils import setup_logging
from core.config        import load_fno_config

# Import shared Feast-based fetcher
from feature_store.feast_client import fetch_fno_features

logger = setup_logging("fno.predict")

def _ensure_dataframe(features_input: Union[str, pd.DataFrame]) -> pd.DataFrame:
    """
    Accept either a Pandas DataFrame or a path to a Parquet/CSV file.
    Return a DataFrame in all cases.
    """
    if isinstance(features_input, pd.DataFrame):
        return features_input.copy()
    elif isinstance(features_input, str) and os.path.exists(features_input):
        # Attempt Parquet first, then CSV
        try:
            return pd.read_parquet(features_input)
        except Exception:
            try:
                return pd.read_csv(features_input)
            except Exception as e:
                logger.error(f"Failed to read features from '{features_input}': {e}")
                return pd.DataFrame()
    else:
        logger.error(f"Features input is neither a DataFrame nor a valid file: {features_input}")
        return pd.DataFrame()


def predict_direction(
    symbol: str,
    features_input: Union[str, pd.DataFrame] = None
) -> pd.Series:
    """
    Load the XGBoost direction model for `symbol` and predict on features_input.
    If features_input is None, fetch features via Feast.
    Returns a pd.Series of probability scores (float between 0 and 1).
    """
    cfg = load_fno_config()
    models_dir = os.path.join(cfg["output_dir"], "models")
    model_path = os.path.join(models_dir, f"{symbol}_direction_model.xgb")

    if not os.path.exists(model_path):
        logger.error(f"Direction model file not found for '{symbol}': {model_path}")
        return pd.Series(dtype=float)

    # Load features
    if features_input is None:
        logger.info(f"No features_input provided—fetching F&O features via Feast for {symbol}")
        try:
            df = fetch_fno_features(symbol)
        except Exception as e:
            logger.error(f"Failed to fetch F&O features for '{symbol}': {e}")
            return pd.Series(dtype=float)
    else:
        df = _ensure_dataframe(features_input)

    if df.empty:
        logger.error(f"No features available for direction prediction (symbol={symbol}).")
        return pd.Series(dtype=float)

    try:
        dmatrix = xgb.DMatrix(df.values, feature_names=list(df.columns))
        model = xgb.Booster()
        model.load_model(model_path)
        proba = model.predict(dmatrix)  # returns numpy array of probabilities
        logger.info(f"Predicted direction probabilities for '{symbol}' on {len(proba)} rows.")
        return pd.Series(proba, index=df.index, name="direction_prob")
    except Exception as e:
        logger.error(f"Direction prediction error for '{symbol}': {e}")
        return pd.Series(dtype=float)


def predict_volatility(
    symbol: str,
    features_input: Union[str, pd.DataFrame] = None
) -> pd.Series:
    """
    Load the volatility model for `symbol` and predict.
    If features_input is None, fetch features via Feast.
    Returns a pd.Series of predicted volatility values.
    """
    cfg = load_fno_config()
    models_dir = os.path.join(cfg["output_dir"], "models")
    model_path = os.path.join(models_dir, f"{symbol}_volatility_model.pkl")

    if not os.path.exists(model_path):
        logger.error(f"Volatility model file not found for '{symbol}': {model_path}")
        return pd.Series(dtype=float)

    # Load features
    if features_input is None:
        logger.info(f"No features_input provided—fetching F&O features via Feast for {symbol}")
        try:
            df = fetch_fno_features(symbol)
        except Exception as e:
            logger.error(f"Failed to fetch F&O features for '{symbol}': {e}")
            return pd.Series(dtype=float)
    else:
        df = _ensure_dataframe(features_input)

    if df.empty:
        logger.error(f"No features available for volatility prediction (symbol={symbol}).")
        return pd.Series(dtype=float)

    try:
        model = joblib.load(model_path)
        vol_pred = model.predict(df.values)  # returns numpy array of floats
        logger.info(f"Predicted volatility for '{symbol}' on {len(vol_pred)} rows.")
        return pd.Series(vol_pred, index=df.index, name="volatility_pred")
    except Exception as e:
        logger.error(f"Volatility prediction error for '{symbol}': {e}")
        return pd.Series(dtype=float)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print("Usage: python predict.py <symbol> [<features_path>]")
        sys.exit(1)
    sym = sys.argv[1]
    feat = sys.argv[2] if len(sys.argv) == 3 else None
    # Default to direction prediction if only symbol provided
    direction_series = predict_direction(sym, feat)
    print(direction_series.to_dict())
    # Also run volatility
    vol_series = predict_volatility(sym, feat)
    print(vol_series.to_dict())
