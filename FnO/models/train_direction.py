# stoxy/fno/models/train_direction.py

import os
import pandas as pd
import xgboost as xgb
from sklearn.metrics import accuracy_score
from core.logging_utils import setup_logging
from core.config        import load_fno_config

logger = setup_logging("fno.train_direction")


def time_based_split_df(df: pd.DataFrame, date_col: str, test_frac: float):
    df = df.sort_values(date_col).reset_index(drop=True)
    n = len(df)
    split_i = int(n * (1 - test_frac))

    train = df.iloc[:split_i]
    test  = df.iloc[split_i:]

    if train[date_col].max() >= test[date_col].min():
        raise RuntimeError(
            f"Time overlap: train.max={train[date_col].max()} ≥ test.min={test[date_col].min()}"
        )

    print(f"[Direction Split] {n:,} rows → train {len(train):,} / test {len(test):,}")
    print(f"[Dates] train max={train[date_col].max()} | test min={test[date_col].min()}")

    return train, test


def train_direction_model(symbol: str, features_input):
    cfg        = load_fno_config()
    models_dir = os.path.join(cfg["output_dir"], "models")
    os.makedirs(models_dir, exist_ok=True)
    model_path = os.path.join(models_dir, f"{symbol}_direction_model.xgb")

    # --- 1) Load DataFrame (sentiment-first) ---
    if isinstance(features_input, pd.DataFrame):
        df = features_input.copy()
    else:
        # features_input is a directory; pick with_sentiment first
        features_dir = features_input
        sent_fn = f"{symbol}_with_sentiment.parquet"
        base_fn = f"{symbol}_features.parquet"
        candidates = [
            fn for fn in (sent_fn, base_fn)
            if os.path.exists(os.path.join(features_dir, fn))
        ]
        if not candidates:
            logger.error(f"{symbol}: no feature file found in {features_dir}; skipping.")
            return
        candidates.sort()
        chosen = candidates[-1]
        path = os.path.join(features_dir, chosen)
        logger.info(f"{symbol}: loading features from {chosen}")
        df = pd.read_parquet(path) if chosen.endswith(".parquet") else pd.read_csv(path)

    if df.empty or "direction" not in df.columns:
        logger.error(f"{symbol}: no 'direction' column found; skipping.")
        return

    # --- 2) Parse & split by date ---
    date_col = cfg["date_column"]
    df[date_col] = pd.to_datetime(df[date_col])
    train_df, test_df = time_based_split_df(df, date_col, cfg.get("test_split", 0.2))

    # --- 3) Prepare X / y ---
    X_train = train_df.drop(columns=["direction"], errors="ignore")
    y_train = train_df["direction"]
    X_test  = test_df.drop(columns=["direction"], errors="ignore")
    y_test  = test_df["direction"]

    # --- 4) Train XGBoost ---
    xgb_params = {
        **{"max_depth": 4, "objective": "binary:logistic", "verbosity": 1},
        **cfg.get("xgb_direction_params", {})
    }
    num_round  = cfg.get("xgb_direction_rounds", 50)
    dtrain     = xgb.DMatrix(X_train, label=y_train, feature_names=list(X_train.columns))
    model      = xgb.train(xgb_params, dtrain, num_boost_round=num_round)

    # --- 5) Evaluate ---
    dtest = xgb.DMatrix(X_test, label=y_test, feature_names=list(X_test.columns))
    preds = model.predict(dtest)
    acc   = accuracy_score(y_test, (preds > 0.5).astype(int))
    logger.info(f"{symbol}: direction accuracy = {acc:.4f}")

    # --- 6) Save ---
    model.save_model(model_path)
    logger.info(f"{symbol}: saved direction model → {model_path}")


def batch_train_direction():
    cfg          = load_fno_config()
    features_dir = os.path.join(cfg["output_dir"], "features")
    for symbol in cfg.get("symbols", []):
        train_direction_model(symbol, features_dir)


if __name__ == "__main__":
    batch_train_direction()
