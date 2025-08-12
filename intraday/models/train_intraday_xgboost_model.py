#!/usr/bin/env python3
import os
import joblib
import pandas as pd

from xgboost import XGBClassifier
from sklearn.metrics import accuracy_score, classification_report

from core.config        import load_intraday_config
from core.logging_utils import setup_logging

logger = setup_logging("intraday.train_xgb")


def time_based_split_df(
    df: pd.DataFrame,
    date_col: str,
    test_frac: float
):
    """
    Splits a time-sorted DataFrame into train/test by fraction.
    Raises if train.max(date_col) >= test.min(date_col).
    Returns (train_df, test_df).
    """
    df_sorted = df.sort_values(date_col).reset_index(drop=True)
    n = len(df_sorted)
    split_i = int(n * (1 - test_frac))

    train = df_sorted.iloc[:split_i]
    test  = df_sorted.iloc[split_i:]

    if train[date_col].max() >= test[date_col].min():
        raise RuntimeError(
            f"Time overlap: train.max={train[date_col].max()} ≥ test.min={test[date_col].min()}"
        )

    print(f"[XGB Split] {n:,} rows → train {len(train):,} / test {len(test):,}")
    print(f"[Dates] train max={train[date_col].max()} | test min={test[date_col].min()}")

    return train, test


def _train_one_symbol(symbol: str, cfg: dict):
    base_dir     = cfg["output_dir"]
    features_dir = os.path.join(base_dir, "features")
    models_dir   = os.path.join(base_dir, "models", "xgboost")
    os.makedirs(models_dir, exist_ok=True)

    # 1) Locate sentiment-enhanced file first
    candidates = [fn for fn in (f"{symbol}_with_sentiment.parquet", f"{symbol}_features.parquet")
                  if os.path.exists(os.path.join(features_dir, fn))]
    if not candidates:
        logger.warning(f"{symbol}: feature file not found in {features_dir}, skipping.")
        return
    candidates.sort()
    chosen = candidates[-1]
    feat_path = os.path.join(features_dir, chosen)
    logger.info(f"{symbol}: loading features from {chosen}")

    # 2) Load & clean
    df = pd.read_parquet(feat_path).dropna().reset_index(drop=True)
    date_col   = cfg.get("date_column", "Date")
    ticker_col = cfg.get("ticker_column", "Ticker")
    target_col = cfg["features"].get("target_column", "next_direction")

    # 3) Identify feature cols
    drop_cols    = [date_col, ticker_col, target_col]
    feature_cols = [c for c in df.columns if c not in drop_cols]
    if not feature_cols:
        logger.error(f"{symbol}: no feature columns in {chosen}, skipping.")
        return

    # 4) Time-based split
    test_frac = cfg.get("test_split", 0.2)
    train_df, test_df = time_based_split_df(df, date_col, test_frac)

    X_train = train_df[feature_cols]
    y_train = train_df[target_col]
    X_test  = test_df[feature_cols]
    y_test  = test_df[target_col]

    # 5) Train classifier
    xgb_cfg    = cfg.get("xgb", {})
    cls_params = xgb_cfg.get("cls_params", {})

    model = XGBClassifier(**cls_params)
    model.fit(
        X_train,
        y_train,
        use_label_encoder=False,
        verbose=False
    )

    # 6) Evaluate
    preds = model.predict(X_test)
    acc   = accuracy_score(y_test, preds)
    logger.info(f"{symbol}: XGBoost accuracy = {acc:.4f}")

    report = classification_report(y_test, preds, zero_division=0)
    logger.debug(f"{symbol} classification report:\n{report}")

    # 7) Save model
    model_path = os.path.join(models_dir, f"{symbol}_xgboost_model.pkl")
    joblib.dump(model, model_path)
    logger.info(f"{symbol}: model saved → {model_path}")


def batch_train_intraday_xgb():
    cfg     = load_intraday_config()
    log_dir = os.path.join(cfg["output_dir"], "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "train_intraday_xgboost.log")
    logger   = setup_logging("intraday.train_xgb", log_file=log_file)

    tickers = cfg.get("underlyings", [])
    if not tickers:
        logger.warning("No tickers defined in config; nothing to train.")
        return

    for symbol in tickers:
        try:
            _train_one_symbol(symbol, cfg)
        except Exception as e:
            logger.error(f"{symbol}: XGBoost training failed: {e}")


if __name__ == "__main__":
    batch_train_intraday_xgb()
