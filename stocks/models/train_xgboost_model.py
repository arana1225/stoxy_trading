import os
import pandas as pd
import xgboost as xgb
import joblib
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import accuracy_score, mean_squared_error
from typing import Union
import numpy as np

from core.config        import load_stocks_config 
from core.logging_utils import setup_logging

logger = setup_logging("stocks.train_xgb")

def time_based_split(df: pd.DataFrame, date_col: str = "Date", train_frac: float = 0.8):
    df.columns = [col.strip() for col in df.columns]
    if date_col not in df.columns:
        candidates = [col for col in df.columns if col.lower() == date_col.lower()]
        if candidates:
            date_col = candidates[0]
        else:
            raise KeyError(f"Date column '{date_col}' not found in DataFrame columns: {df.columns.tolist()}")
    df = df.sort_values(date_col).reset_index(drop=True)
    df = df.astype({col: 'float64' for col in df.select_dtypes(include='int').columns})
    n        = len(df)
    split_ix = int(n * train_frac)
    train    = df.iloc[:split_ix]
    test     = df.iloc[split_ix:]
    if len(test) > 0 and train[date_col].max() >= test[date_col].min():
        raise RuntimeError(
            f"Time overlap: train.max={train[date_col].max()} ≥ test.min={test[date_col].min()}"
        )
    print(f"[Split] {n:,} rows → train {len(train):,} / test {len(test):,}")
    print(f"[Dates] train max={train[date_col].max()} | test min={test[date_col].min() if len(test) else 'N/A'}")
    print("Columns in DataFrame:", df.columns.tolist())
    print("Date col dtype:", df[date_col].dtype if date_col in df.columns else "NOT FOUND")
    print([repr(col) for col in df.columns])
    return train, test

def _ensure_dataframe(input_data: Union[str, pd.DataFrame]) -> pd.DataFrame:
    if isinstance(input_data, pd.DataFrame):
        return input_data.copy()
    if isinstance(input_data, str) and os.path.exists(input_data):
        try:
            return pd.read_parquet(input_data)
        except:
            return pd.read_csv(input_data)
    raise FileNotFoundError(f"Cannot load features from: {input_data}")

def train_xgboost_models(symbol: str, features_input: Union[str, pd.DataFrame]):
    cfg = load_stocks_config()
    output_dir = cfg["output_dir"]
    models_dir = os.path.join(output_dir, "models")
    os.makedirs(models_dir, exist_ok=True)

    # Load & sort features
    df = _ensure_dataframe(features_input)
    df = df.sort_values(by=[cfg["ticker_column"], cfg["date_column"]])
    if df.empty:
        logger.error(f"No feature data for {symbol}, skipping training.")
        return

    # Label-encode ticker for pooled model
    if cfg["ticker_column"] in df.columns:
        le = LabelEncoder()
        df[cfg["ticker_column"]] = le.fit_transform(df[cfg["ticker_column"]])
        joblib.dump(le, os.path.join(models_dir, "ticker_encoder.pkl"))
        print("Columns available before split:", df.columns.tolist())
        print("Sample data:", df.head())
        logger.info(f"Saved ticker encoder with {len(le.classes_)} classes.")

    # --- Multi-horizon handling ---
    horizons  = cfg.get("multi_horizon", [1, 5, 21, 63])  # 1d, 1w, 1mo, 3mo
    price_col = cfg["price_column"]
    dir_col   = cfg["direction_column"]
    date_col  = cfg["date_column"]

    # 1. Generate shifted targets for all required horizons (close_t+N)
    for h in horizons:
        df[f"{price_col}_t+{h}"] = df.groupby(cfg["ticker_column"])[price_col].shift(-h)
    df[dir_col] = (df[f"{price_col}_t+1"] > df[price_col]).astype(int)  # next-day direction

    df.dropna(inplace=True)
    if df.empty:
        logger.error(f"After dropna, no valid rows for {symbol}.")
        return

    # Prepare full_df with Date included for split, then X, y sets
    targets = [f"{price_col}_t+{h}" for h in horizons]
    X = df.drop(columns=[date_col, price_col] + targets + [dir_col], errors="ignore")
    full_df = pd.concat(
        [df[date_col], X, df[dir_col].rename(dir_col)] +
        [df[t].rename(t) for t in targets],
        axis=1
    ).dropna()

    if date_col not in full_df.columns:
        raise ValueError(f"[{symbol}] date_col '{date_col}' missing in full_df, columns: {full_df.columns.tolist()}")

    print("Columns before split:", full_df.columns.tolist())
    train_df, test_df = time_based_split(
        full_df,
        date_col=date_col,
        train_frac=1 - cfg.get("test_split", 0.2)
    )

    # Remove Date and targets from X for model training
    X_train = train_df.drop([date_col, dir_col] + targets, axis=1, errors="ignore")
    X_test  = test_df.drop([date_col, dir_col] + targets, axis=1, errors="ignore")
    feature_list = list(X_train.columns)
    features_path = os.path.join(models_dir, f"{symbol}_xgb_features.npy")
    np.save(features_path, feature_list)
    logger.info(f"Saved XGB feature columns to {features_path}")

    y_dir_train = train_df[dir_col]
    y_dir_test = test_df[dir_col]

    # 1) Train direction classifier (still based on next-day)
    cls_model  = xgb.XGBClassifier(**cfg.get("xgb_cls_params", {}))
    cls_model.fit(X_train, y_dir_train)
    preds = cls_model.predict(X_test)
    acc   = accuracy_score(y_dir_test, preds)
    logger.info(f"{symbol} Direction Accuracy: {acc:.4f}")
    joblib.dump({'model': cls_model, 'features': feature_list},
            os.path.join(models_dir, f"xgb_direction_classifier_{symbol}.pkl"))

    # 2) Train close regressors for ALL horizons, including next-day, 5d, 21d, 63d
    for h in horizons:
        y_train = train_df[f"{price_col}_t+{h}"]
        y_test  = test_df[f"{price_col}_t+{h}"]
        model = xgb.XGBRegressor(**cfg.get("xgb_reg_params", {}))
        model.fit(X_train, y_train)
        rmse = np.sqrt(mean_squared_error(y_test, model.predict(X_test)))
        logger.info(f"{symbol} Close t+{h} RMSE: {rmse:.4f}")
        joblib.dump({'model': model, 'features': feature_list},
                os.path.join(models_dir, f"xgb_close_regressor_t+{h}_{symbol}.pkl"))

    # 3) High/Low range regressors (if you have these targets in your features)
    y_range = {
        "High_t+1": train_df.get("High_t+1"),
        "Low_t+1":  train_df.get("Low_t+1")
    }
    for label, series in y_range.items():
        if series is None or series.isnull().all():
            continue
        m = xgb.XGBRegressor(**cfg.get("xgb_reg_params", {}))
        m.fit(X_train, series)
        rmse_r = mean_squared_error(test_df.get(label), m.predict(X_test), squared=False)
        logger.info(f"{symbol} {label} RMSE: {rmse_r:.4f}")
        joblib.dump({'model': m, 'features': feature_list}, os.path.join(models_dir, f"xgb_{label}_{symbol}.pkl"))

def batch_train_xgb():
    cfg          = load_stocks_config()
    features_dir = os.path.join(cfg["output_dir"], "features")

    for symbol in cfg["underlyings"]:
        # pick sentiment-augmented first, else original
        patterns = [f"{symbol}_with_sentiment", f"{symbol}_features"]
        candidates = [
            fn for fn in os.listdir(features_dir)
            if any(fn.startswith(p) for p in patterns)
        ]
        if not candidates:
            logger.warning(f"No features for {symbol}, skipping.")
            continue

        candidates.sort()
        feat_path = os.path.join(features_dir, candidates[-1])
        logger.info(f"Using features for {symbol}: {candidates[-1]}")
        train_xgboost_models(symbol, feat_path)
        

if __name__ == "__main__":
    batch_train_xgb()
