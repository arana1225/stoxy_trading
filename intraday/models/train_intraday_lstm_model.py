#!/usr/bin/env python3
import os
import numpy as np
import pandas as pd
import joblib

from sklearn.preprocessing import StandardScaler
from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import LSTM, Dropout, Dense
from tensorflow.keras.optimizers import Adam

from core.config        import load_intraday_config
from core.logging_utils import setup_logging

logger = setup_logging("intraday.train_lstm")


def time_based_sequence_split(
    dates: np.ndarray,
    X: np.ndarray,
    y: np.ndarray,
    test_frac: float = 0.2
):
    """
    Splits sequences (X, y) by time: last test_frac of sequences → test set.
    Raises on train_date ≥ test_date.
    """
    n_seq   = len(X)
    split_i = int(n_seq * (1 - test_frac))

    train_dates = dates[:split_i]
    test_dates  = dates[split_i:]

    if train_dates.max() >= test_dates.min():
        raise RuntimeError(
            f"Data leakage: train.max={train_dates.max()} ≥ test.min={test_dates.min()}"
        )

    print(f"[Split] {n_seq:,} sequences → train {split_i:,} / test {n_seq-split_i:,}")
    print(f"[Dates] train max={train_dates.max()} | test min={test_dates.min()}")

    return X[:split_i], X[split_i:], y[:split_i], y[split_i:]


def _train_one_symbol(symbol: str, cfg: dict):
    base_dir     = cfg["output_dir"]
    features_dir = os.path.join(base_dir, "features")
    models_dir   = os.path.join(base_dir, "models", "lstm")
    os.makedirs(models_dir, exist_ok=True)

    # 1) Locate the correct feature file (sentiment-first)
    candidates = [fn for fn in (f"{symbol}_with_sentiment.parquet", f"{symbol}_features.parquet")
                  if os.path.exists(os.path.join(features_dir, fn))]
    if not candidates:
        logger.warning(f"{symbol}: no feature file in {features_dir}, skipping.")
        return
    candidates.sort()
    chosen = candidates[-1]
    feat_path = os.path.join(features_dir, chosen)
    logger.info(f"{symbol}: loading features from {chosen}")

    # 2) Load & clean
    df = pd.read_parquet(feat_path).dropna().reset_index(drop=True)
    date_col   = cfg.get("date_column", "Date")
    target_col = cfg["features"]["target_column"]
    ticker_col = cfg.get("ticker_column", "Ticker")

    # 3) Prepare X_raw and y_all
    drop_cols    = [date_col, ticker_col, target_col]
    feature_cols = [c for c in df.columns if c not in drop_cols]
    if not feature_cols:
        logger.error(f"{symbol}: no feature columns in {chosen}, skipping.")
        return

    X_raw = df[feature_cols].values
    y_all = df[target_col].values

    # 4) Sequence length & date sequences
    win = cfg["lstm"]["window_length"]
    if len(X_raw) < win + 1:
        logger.warning(f"{symbol}: only {len(X_raw)} rows (< window {win}), skipping.")
        return
    dates_seq = df[date_col].values[win:]

    # 5) Scale features
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X_raw)
    scaler_path = os.path.join(models_dir, f"{symbol}_lstm_scaler.pkl")
    joblib.dump(scaler, scaler_path)
    logger.info(f"{symbol}: saved scaler → {scaler_path}")

    # 6) Build sequences
    X_seq = np.array([X_scaled[i-win:i] for i in range(win, len(X_scaled))])
    y_seq = y_all[win:]

    # 7) Time-based split
    test_frac = cfg.get("test_split", 0.2)
    X_train, X_test, y_train, y_test = time_based_sequence_split(
        dates_seq, X_seq, y_seq, test_frac
    )

    # 8) Build & train LSTM model
    lstm_cfg = cfg["lstm"]
    units    = lstm_cfg["units"]
    dropout  = lstm_cfg["dropout"]
    lr       = lstm_cfg["lr"]

    model = Sequential()
    if isinstance(units, (list, tuple)) and len(units) >= 2:
        model.add(LSTM(units[0], return_sequences=True,
                       input_shape=(win, X_seq.shape[2])))
        model.add(Dropout(dropout))
        model.add(LSTM(units[1]))
        model.add(Dropout(dropout))
    else:
        u = units if isinstance(units, int) else units[0]
        model.add(LSTM(u, input_shape=(win, X_seq.shape[2])))
        model.add(Dropout(dropout))

    model.add(Dense(1, activation="sigmoid"))
    model.compile(
        loss="binary_crossentropy",
        optimizer=Adam(learning_rate=lr),
        metrics=["accuracy"]
    )

    history = model.fit(
        X_train, y_train,
        validation_data=(X_test, y_test),
        epochs=lstm_cfg["epochs"],
        batch_size=lstm_cfg["batch_size"],
        verbose=1
    )

    # 9) Evaluate & save
    loss, acc = model.evaluate(X_test, y_test, verbose=0)
    logger.info(f"{symbol}: test acc={acc:.4f}")

    model_path = os.path.join(models_dir, f"{symbol}_lstm_model.h5")
    model.save(model_path)
    logger.info(f"{symbol}: saved model → {model_path}")


def batch_train_intraday_lstm():
    cfg     = load_intraday_config()
    log_dir = os.path.join(cfg["output_dir"], "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "train_intraday_lstm.log")
    logger   = setup_logging("intraday.train_lstm", log_file=log_file)

    for symbol in cfg.get("underlyings", []):
        try:
            _train_one_symbol(symbol, cfg)
        except Exception as e:
            logger.error(f"{symbol}: training failed: {e}")


if __name__ == "__main__":
    batch_train_intraday_lstm()
