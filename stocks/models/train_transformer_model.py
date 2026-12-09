import os
import json
import joblib
import numpy as np
import pandas as pd
import datetime as dt
from services.learning.leakage_guard import (
    check_no_future_features,
    check_accuracy_sanity,
    list_target_like_columns,
)

from keras.models import Model
from keras.layers import (
    Input,
    MultiHeadAttention,
    Dropout,
    LayerNormalization,
    Dense,
    GlobalAveragePooling1D,
)
from keras.optimizers import Adam
from sklearn.preprocessing import MinMaxScaler
from keras.losses import MeanSquaredError, BinaryCrossentropy

from core.config import load_stocks_config, get_training_symbols
from core.logging_utils import setup_logging

# NEW: performance logging + thresholds
from services.learning.performance_tracker import log_performance, THRESHOLDS
from services.learning.registry_utils import _load_best_models
logger = setup_logging("stocks.train_transformer")


def _load_data(path: str) -> pd.DataFrame:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Features file not found: {path}")
    try:
        return pd.read_parquet(path)
    except Exception:
        return pd.read_csv(path)


def _scale_features(X: np.ndarray, scaler_path: str) -> np.ndarray:
    if os.path.exists(scaler_path):
        scaler = joblib.load(scaler_path)
        Xs = scaler.transform(X)
        logger.info(f"Loaded scaler from {scaler_path}")
    else:
        scaler = MinMaxScaler()
        Xs = scaler.fit_transform(X)
        joblib.dump(scaler, scaler_path)
        logger.info(f"Fitted & saved new scaler to {scaler_path}")
    return Xs


def time_based_sequence_split(
    dates: np.ndarray,
    X: np.ndarray,
    y_close: np.ndarray,
    y_dir: np.ndarray,
    y_multi: np.ndarray,
    test_frac: float = 0.2
):
    n_seq = len(X)
    split_i = int(n_seq * (1 - test_frac))

    train_dates = dates[:split_i]
    test_dates = dates[split_i:]

    if train_dates.max() >= test_dates.min():
        raise RuntimeError(
            f"Transformer split leak: train.max={train_dates.max()} ≥ test.min={test_dates.min()}"
        )

    logger.info(
        f"[Transformer Split] {n_seq:,} seqs → train {split_i:,} / test {n_seq-split_i:,}")
    logger.info(
        f"[Dates] train max={train_dates.max()} | test min={test_dates.min()}")

    return (
        X[:split_i],   X[split_i:],
        y_close[:split_i], y_close[split_i:],
        y_dir[:split_i],   y_dir[split_i:],
        y_multi[:split_i], y_multi[split_i:]
    )


def _create_sequences(X: np.ndarray, labels: dict, seq_len: int):
    y_close = np.array(labels['close_t+1'])
    y_dir = np.array(labels['direction'])
    multi_keys = sorted(
        [k for k in labels if k.startswith('close_t+') and k != "close_t+1"])
    y_multi = np.vstack([labels[k] for k in multi_keys]
                        ).T if multi_keys else np.empty((len(y_close), 0))

    Xs, yc, yd, ym = [], [], [], []
    for i in range(seq_len, len(X)):
        Xs.append(X[i-seq_len:i])
        yc.append(y_close[i])
        yd.append(y_dir[i])
        ym.append(y_multi[i] if multi_keys else [])
    return np.array(Xs), np.array(yc), np.array(yd), np.array(ym)


def _build_transformer(seq_len: int, n_features: int, num_multi: int, cfg: dict) -> Model:
    num_heads = cfg.get("num_heads", 4)
    key_dim = cfg.get("key_dim", 16)
    ff_dim = cfg.get("ff_dim", 64)
    drop_rate = cfg.get("dropout_rate", 0.2)
    lr = cfg.get("learning_rate", 1e-4)

    inp = Input(shape=(seq_len, n_features), name="transformer_input")
    attn = MultiHeadAttention(num_heads=num_heads, key_dim=key_dim)(inp, inp)
    attn = Dropout(drop_rate)(attn)
    out1 = LayerNormalization(epsilon=1e-6)(inp + attn)

    ff = Dense(ff_dim, activation="relu")(out1)
    ff = Dense(n_features)(ff)
    ff = Dropout(drop_rate)(ff)
    out2 = LayerNormalization(epsilon=1e-6)(out1 + ff)

    pooled = GlobalAveragePooling1D()(out2)
    close_out = Dense(1, name="close_output")(pooled)
    dir_out = Dense(1, activation="sigmoid", name="direction_output")(pooled)
    multi_out = Dense(num_multi, name="multi_day_output")(
        pooled) if num_multi > 0 else None

    outputs = [close_out, dir_out]
    losses = {
        "close_output":      MeanSquaredError(),
        "direction_output":  BinaryCrossentropy(),
    }
    metrics = {"direction_output": "accuracy"}
    if num_multi > 0:
        outputs.append(multi_out)
        losses["multi_day_output"] = MeanSquaredError()

    model = Model(inputs=inp, outputs=outputs)
    model.compile(
        optimizer=Adam(learning_rate=lr),
        loss=losses,
        metrics=metrics
    )
    return model


def train_transformer_model(symbol: str, version: int = 1) -> bool:
    cfg = load_stocks_config()
    base = cfg["output_dir"]
    features_dir = os.path.join(base, "features")
    models_dir = os.path.join(base, "models")
    logs_dir = os.path.join(base, "logs")
    os.makedirs(models_dir, exist_ok=True)
    os.makedirs(logs_dir, exist_ok=True)

    sent_fn = f"{symbol}_with_sentiment.parquet"
    feat_fn = f"{symbol}_features.parquet"
    candidates = [
        fn for fn in (sent_fn, feat_fn)
        if os.path.exists(os.path.join(features_dir, fn))
    ]
    if not candidates:
        raise FileNotFoundError(
            f"No feature file for {symbol} in {features_dir}")
    chosen = sorted(candidates)[-1]
    feats_path = os.path.join(features_dir, chosen)
    logger.info(f"Loading features for {symbol} from {chosen}")

    df = _load_data(feats_path)
    df = df.sort_values(cfg["date_column"]).dropna()
    df = df.astype(
        {col: 'float64' for col in df.select_dtypes(include='int').columns})
    price_col = cfg["price_column"]
    dir_col = cfg["direction_column"]
    horizons = cfg["multi_horizon"]

    for h in horizons:
        df[f"{price_col}_t+{h}"] = df[price_col].shift(-h)
    df[dir_col] = (df[f"{price_col}_t+1"] > df[price_col]).astype(int)
    df.dropna(inplace=True)

    drop_cols = [cfg["date_column"], price_col, "Ticker"] + \
        list_target_like_columns(df.columns, horizons, extra_columns=[dir_col])
    feature_cols = [c for c in df.columns if c not in drop_cols and df[c].dtype in [
        np.float64, np.int64]]
    logger.info(f"Feature columns for Transformer: {feature_cols}")
    X_raw = df[feature_cols].values
    # 🚨 Guard: no *_t+N leakage
    check_no_future_features(df[feature_cols], price_col, horizons)
    labels = {
        "close_t+1": df[f"{price_col}_t+1"].tolist(),
        "direction": df[dir_col].tolist()
    }
    for h in horizons[1:]:
        labels[f"{price_col}_t+{h}"] = df[f"{price_col}_t+{h}"].tolist()

    scaler_path = os.path.join(models_dir, f"{symbol}_transformer_scaler.pkl")
    Xs = _scale_features(X_raw, scaler_path)

    seq_len = cfg["transformer_params"]["window_length"]
    X_seq, y_close, y_dir, y_multi = _create_sequences(Xs, labels, seq_len)
    dates = df[cfg["date_column"]].values[seq_len:]

    (
        X_train, X_test,
        yc_train, yc_test,
        yd_train, yd_test,
        ym_train, ym_test
    ) = time_based_sequence_split(dates, X_seq, y_close, y_dir, y_multi, cfg.get("test_split", 0.2))

    num_multi = y_multi.shape[1]
    model = _build_transformer(
        seq_len, X_seq.shape[2], num_multi, cfg["transformer_params"])
    history = model.fit(
        X_train,
        {"close_output": yc_train, "direction_output": yd_train,
            "multi_day_output": ym_train},
        validation_data=(
            X_test,
            {"close_output": yc_test, "direction_output": yd_test,
                "multi_day_output": ym_test}
        ),
        epochs=cfg["transformer_params"]["epochs"],
        batch_size=cfg["transformer_params"]["batch_size"],
        verbose=1
    )

    # Save model, history, features
    model_path = os.path.join(models_dir, f"{symbol}_transformer_model.keras")
    hist_path = os.path.join(logs_dir,   f"{symbol}_transformer_history.csv")
    feat_path = os.path.join(models_dir, f"{symbol}_transformer_features.npy")
    model.save(model_path)
    pd.DataFrame(history.history).to_csv(hist_path, index=False)
    np.save(feat_path, np.array(feature_cols))
    logger.info(f"Transformer model, history & features saved for '{symbol}'")

    # --- NEW: threshold guard + log performance ---
    try:
        val_acc_series = history.history.get("val_direction_output_accuracy") or \
            history.history.get("val_direction_output_acc") or []
        val_acc = float(max(val_acc_series)) if val_acc_series else 0.0
        # 🚨 Guard: suspicious accuracy detection
        check_accuracy_sanity(val_acc, threshold=0.95)
        log_performance(
            f"transformer_direction_{symbol}", version, {"1d": val_acc})
        th = THRESHOLDS.get("1d", 0.55)
        if val_acc < th:
            logger.warning(
                f"{symbol} Transformer failed threshold: val_acc={val_acc:.4f} < th={th:.2f}")
            return False
        else:
            logger.info(
                f"{symbol} Transformer passed threshold: val_acc={val_acc:.4f} ≥ th={th:.2f}")
    except Exception as e:
        logger.error(f"Could not log Transformer metrics for {symbol}: {e}")
        return False

    return True


def batch_train_transformer():
    cfg = load_stocks_config()

    # 🔑 Load symbols from best_models.json if present
    best_models = _load_best_models()
    if best_models:
        symbols = list(best_models.keys())
        logger.info(
            f"✅ Using best_models.json → limiting Transformer training to {symbols}")
    else:
        symbols = get_training_symbols(cfg)
        logger.info(
            f"⚠️ No best_models.json found → training all from config: {symbols}")

    all_passed = True
    for sym in symbols:
        try:
            passed = train_transformer_model(sym)
            if not passed:
                all_passed = False
        except Exception as e:
            logger.error(f"Transformer training failed for {sym}: {e}")
            all_passed = False

    # 🔑 Registry bump only if all symbols pass
    registry_file = "model_registry.json"
    if all_passed:
        try:
            if os.path.exists(registry_file):
                with open(registry_file) as f:
                    reg = json.load(f)
            else:
                reg = {}
            reg["transformer"] = {
                "version": reg.get("transformer", {}).get("version", 0) + 1,
                "last_retrain": dt.datetime.now().isoformat(),
                "reason": "init/batch"
            }
            with open(registry_file, "w") as f:
                json.dump(reg, f, indent=2)
            logger.info("Updated registry for Transformer.")
        except Exception as e:
            logger.error(f"Failed to update Transformer registry: {e}")
    else:
        logger.warning(
            "Some Transformer symbols failed thresholds → registry not updated.")


if __name__ == "__main__":
    batch_train_transformer()
