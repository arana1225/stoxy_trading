#!/usr/bin/env python3
# File: stocks/models/train_lstm_model.py

import os
import numpy as np
import pandas as pd
from keras.models import Model
from keras.layers import Input, LSTM, Dense, Dropout
from keras.optimizers import Adam
from sklearn.preprocessing import MinMaxScaler
import joblib

from core.config        import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.train_lstm")


def time_based_sequence_split(
    dates: np.ndarray,
    X: np.ndarray,
    y_close: np.ndarray,
    y_dir: np.ndarray,
    y_multi: np.ndarray,
    test_frac: float = 0.2
):
    n_seq = len(X)
    split_ix = int(n_seq * (1 - test_frac))

    train_dates = dates[:split_ix]
    test_dates  = dates[split_ix:]

    if train_dates.max() >= test_dates.min():
        raise RuntimeError(
            f"LSTM split leak: train_dates.max={train_dates.max()} ≥ test_dates.min={test_dates.min()}"
        )

    print(f"[LSTM Split] {n_seq} seqs → train {split_ix} / test {n_seq - split_ix}")
    print(f"[LSTM Dates] train max={train_dates.max()} | test min={test_dates.min()}")

    return (
        X[:split_ix], X[split_ix:],
        y_close[:split_ix], y_close[split_ix:],
        y_dir[:split_ix], y_dir[split_ix:],
        y_multi[:split_ix], y_multi[split_ix:]
    )


def _load_features(features_dir: str, symbol: str) -> pd.DataFrame:
    sent_fn = f"{symbol}_with_sentiment.parquet"
    orig_fn = f"{symbol}_features.parquet"
    candidates = []
    if os.path.exists(os.path.join(features_dir, sent_fn)):
        candidates.append(sent_fn)
    if os.path.exists(os.path.join(features_dir, orig_fn)):
        candidates.append(orig_fn)
    if not candidates:
        raise FileNotFoundError(f"No feature file for {symbol} in {features_dir}")
    candidates.sort()
    chosen = candidates[-1]
    path = os.path.join(features_dir, chosen)
    try:
        df = pd.read_parquet(path)
    except Exception:
        df = pd.read_csv(path)
    logger.info(f"Loaded features for {symbol} from {chosen}")
    return df


def _scale_features(X: np.ndarray, scaler_path: str):
    if os.path.exists(scaler_path):
        scaler = joblib.load(scaler_path)
        X_scaled = scaler.transform(X)
        logger.info(f"Loaded scaler from {scaler_path}")
    else:
        scaler = MinMaxScaler()
        X_scaled = scaler.fit_transform(X)
        joblib.dump(scaler, scaler_path)
        logger.info(f"Fitted & saved new scaler to {scaler_path}")
    return X_scaled


def _create_sequences(X: np.ndarray, labels: dict, seq_len: int, multi_horizons: list):
    """
    X: 2D np.ndarray, labels: dict of 1D lists, seq_len: int, multi_horizons: list of int
    Returns: Xs, yc, yd, ym (arrays for model)
    """
    y_close = np.array(labels['close_t+1'])
    y_dir   = np.array(labels['direction'])
    # Multi-horizon: get all close_t+h labels
    multi_keys = [f"close_t+{h}" for h in multi_horizons if h != 1]
    y_multi = np.vstack([labels[k] for k in multi_keys]).T if multi_keys else np.empty((len(y_close), 0))

    Xs, yc, yd, ym = [], [], [], []
    for i in range(seq_len, len(X)):
        Xs.append(X[i-seq_len:i])
        yc.append(y_close[i])
        yd.append(y_dir[i])
        ym.append(y_multi[i] if multi_keys else [])
    return np.array(Xs), np.array(yc), np.array(yd), np.array(ym)


def _build_lstm_model(seq_len: int, num_features: int, cfg: dict) -> Model:
    units    = cfg['lstm_params']['lstm_units']
    dropout  = cfg['lstm_params']['dropout_rate']
    lr       = cfg['lstm_params']['learning_rate']
    horizons = cfg['multi_horizon']

    inp = Input(shape=(seq_len, num_features), name="lstm_input")
    x = LSTM(units[0], return_sequences=(len(units) > 1))(inp)
    x = Dropout(dropout)(x)
    if len(units) > 1:
        x = LSTM(units[1])(x)
        x = Dropout(dropout)(x)

    close_out = Dense(1, name="close_output")(x)
    dir_out   = Dense(1, activation="sigmoid", name="direction_output")(x)
    multi_out = Dense(len(horizons) - 1, name="multi_day_output")(x)

    model = Model(inp, [close_out, dir_out, multi_out])
    model.compile(
        optimizer=Adam(learning_rate=lr),
        loss={
            "close_output":      "mse",
            "direction_output":  "binary_crossentropy",
            "multi_day_output":  "mse"
        },
        metrics={"direction_output": "accuracy"}
    )
    return model


def train_lstm_model(symbol: str):
    """Full LSTM training pipeline for one stock symbol."""
    cfg          = load_stocks_config()
    seq_len      = cfg['lstm_params']['window_length']
    epochs       = cfg['lstm_params']['epochs']
    batch_size   = cfg['lstm_params']['batch_size']
    price_col    = cfg['price_column']
    dir_col      = cfg['direction_column']
    horizons     = cfg['multi_horizon']

    base         = cfg['output_dir']
    features_dir = os.path.join(base, "features")
    model_dir    = os.path.join(base, "models")
    log_dir      = os.path.join(base, "logs")
    os.makedirs(model_dir, exist_ok=True)
    os.makedirs(log_dir, exist_ok=True)

    # 1) Load & sort
    df = _load_features(features_dir, symbol)
    df = df.sort_values(cfg['date_column']).dropna()
    df = df.astype({col: 'float64' for col in df.select_dtypes(include='int').columns})

    # 2) Prepare targets for all horizons (multi-horizon ready)
    for h in horizons:
        df[f"{price_col}_t+{h}"] = df[price_col].shift(-h)
    df[dir_col] = (df[f"{price_col}_t+1"] > df[price_col]).astype(int)
    df.dropna(inplace=True)

    # 3) Build raw X and labels dict (DROP non-numeric columns safely!)
    drop_cols = [cfg['date_column'], price_col, cfg["ticker_column"]] \
        + [f"{price_col}_t+{h}" for h in horizons] + [dir_col]
    X_raw = df.drop(columns=drop_cols, errors="ignore")
    X_raw = X_raw.select_dtypes(include=['float64', 'int64'])
    logger.info(f"Feature columns for LSTM: {list(X_raw.columns)}")
    X_raw = X_raw.values
    # Save the feature column order for later prediction use
    feature_cols = list(df.drop(columns=drop_cols, errors="ignore").select_dtypes(include=['float64', 'int64']).columns)
    features_path = os.path.join(model_dir, f"{symbol}_lstm_features.npy")
    np.save(features_path, feature_cols)
    logger.info(f"Saved LSTM feature list ({len(feature_cols)} cols) for {symbol} to {features_path}")

    labels = {
        "close_t+1": df[f"{price_col}_t+1"].tolist(),
        "direction":  df[dir_col].tolist()
    }
    for h in horizons[1:]:
        labels[f"close_t+{h}"] = df[f"{price_col}_t+{h}"].tolist()

    # 4) Scale features
    scaler_path = os.path.join(model_dir, f"{symbol}_lstm_scaler.save")
    X_scaled    = _scale_features(X_raw, scaler_path)

    # 5) Create sequences + corresponding end-of-window dates
    X_seq, y_close, y_dir, y_multi = _create_sequences(X_scaled, labels, seq_len, horizons)
    dates = df[cfg['date_column']].values[seq_len:]  # one date per sequence

    # 6) Time-based split + leak check
    X_train, X_test, yc_train, yc_test, yd_train, yd_test, ym_train, ym_test = \
        time_based_sequence_split(
            dates,
            X_seq, y_close, y_dir, y_multi,
            test_frac=cfg.get('test_split', 0.2)
        )

    # 7) Build & train
    model = _build_lstm_model(seq_len, X_seq.shape[2], cfg)
    logger.info(f"Training {symbol} LSTM: epochs={epochs}, batch={batch_size}")
    history = model.fit(
        X_train,
        {"close_output": yc_train,
         "direction_output": yd_train,
         "multi_day_output": ym_train},
        validation_data=(
            X_test,
            {"close_output": yc_test,
             "direction_output": yd_test,
             "multi_day_output": ym_test}
        ),
        epochs=epochs,
        batch_size=batch_size,
        verbose=1
    )

    # 8) Save model & history
    model_path   = os.path.join(model_dir, f"{symbol}_lstm_model.keras")
    history_path = os.path.join(log_dir,   f"{symbol}_lstm_history.csv")
    model.save(model_path)
    pd.DataFrame(history.history).to_csv(history_path, index=False)
    logger.info(f"Saved LSTM model → {model_path} and history → {history_path}")


def batch_train_lstm():
    cfg = load_stocks_config()
    for sym in cfg["underlyings"]:
        try:
            train_lstm_model(sym)
        except Exception as e:
            logger.error(f"Failed LSTM training for {sym}: {e}")


if __name__ == "__main__":
    batch_train_lstm()
