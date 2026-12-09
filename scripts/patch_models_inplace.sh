#!/usr/bin/env bash
set -euo pipefail

# Run from repo root
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "[stoxy] In-place patch for existing models/* files"

# Helpers
backup_and_write() {
  local target="$1"
  local marker="$2"
  local content="${3-}"   # <-- the - makes it safe if $3 is missing
  if [[ -f "$target" ]]; then
    cp -f "$target" "${target}.bak"
    echo "[stoxy] Backup: ${target}.bak"
  else
    mkdir -p "$(dirname "$target")"
  fi
  cat > "$target" <<"$marker"
$content
$marker
  echo "[stoxy] Wrote: $target"
}


# ======================================================================
# 1) XGBoost TRAIN
# ======================================================================
XGB_TRAIN="stocks/models/train_xgboost_model.py"
backup_and_write "$XGB_TRAIN" PY <<'PY'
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
        candidates = [c for c in df.columns if c.lower() == date_col.lower()]
        if candidates:
            date_col = candidates[0]
        else:
            raise KeyError(f"Date column '{date_col}' not found; cols={df.columns.tolist()}")

    df = df.sort_values(date_col).reset_index(drop=True)
    df = df.astype({col: 'float64' for col in df.select_dtypes(include='int').columns})
    n = len(df)
    split_ix = int(n * train_frac)
    train = df.iloc[:split_ix]
    test  = df.iloc[split_ix:]
    if len(test) > 0 and train[date_col].max() >= test[date_col].min():
        raise RuntimeError(f"Time overlap: train.max={train[date_col].max()} ≥ test.min={test[date_col].min()}")
    return train, test

def _ensure_dataframe(input_data: Union[str, pd.DataFrame]) -> pd.DataFrame:
    if isinstance(input_data, pd.DataFrame):
        return input_data.copy()
    if isinstance(input_data, str) and os.path.exists(input_data):
        try:
            return pd.read_parquet(input_data)
        except Exception:
            return pd.read_csv(input_data)
    raise FileNotFoundError(f"Cannot load features from: {input_data}")

def train_xgboost_models(symbol: str, features_input: Union[str, pd.DataFrame]):
    cfg        = load_stocks_config()
    output_dir = cfg["output_dir"]
    models_dir = os.path.join(output_dir, "models")
    os.makedirs(models_dir, exist_ok=True)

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
        logger.info(f"Saved ticker encoder with {len(le.classes_)} classes.")

    horizons  = cfg["multi_horizon"]
    price_col = cfg["price_column"]
    dir_col   = cfg["direction_column"]
    date_col  = cfg["date_column"]

    # Shifted targets
    for h in horizons:
        df[f"{price_col}_t+{h}"] = df.groupby(cfg["ticker_column"])[price_col].shift(-h)
    df[dir_col] = (df[f"{price_col}_t+1"] > df[price_col]).astype(int)
    df.dropna(inplace=True)
    if df.empty:
        logger.error(f"After dropna, no valid rows for {symbol}.")
        return

    # Feature matrix (keep only numeric features)
    drop_cols = [date_col, price_col] + [f"{price_col}_t+{h}" for h in horizons] + [dir_col]
    X = df.drop(columns=drop_cols, errors="ignore")
    X = X.select_dtypes(include=["float64", "int64"])
    feature_list = list(X.columns)

    # Prepare split frame with targets & date
    df_trainable = pd.concat(
        [df[date_col], X, df[dir_col].rename(dir_col), df[f"{price_col}_t+1"].rename(f"{price_col}_t+1")],
        axis=1
    ).dropna()

    if date_col not in df_trainable.columns:
        raise ValueError(f"[{symbol}] missing date_col '{date_col}' in frame")

    train_df, test_df = time_based_split(
        df_trainable, date_col=date_col, train_frac=1 - cfg.get("test_split", 0.2)
    )

    X_train = train_df.drop([date_col, dir_col, f"{price_col}_t+1"], axis=1, errors="ignore")
    X_test  = test_df.drop([date_col, dir_col, f"{price_col}_t+1"], axis=1, errors="ignore")

    y_dir_train  = train_df[dir_col]
    y_dir_test   = test_df[dir_col]
    y_next_train = train_df[f"{price_col}_t+1"]
    y_next_test  = test_df[f"{price_col}_t+1"]

    # Direction classifier
    cls_model = xgb.XGBClassifier(**cfg.get("xgb_cls_params", {}))
    cls_model.fit(X_train, y_dir_train)
    preds = cls_model.predict(X_test)
    acc   = accuracy_score(y_dir_test, preds)
    logger.info(f"[{symbol}] Direction Acc: {acc:.4f}")
    joblib.dump({'model': cls_model, 'features': feature_list},
                os.path.join(models_dir, f"xgb_direction_classifier_{symbol}.pkl"))

    # Next-day close regressor (legacy, we also save per-horizon below)
    reg_model = xgb.XGBRegressor(**cfg.get("xgb_reg_params", {}))
    reg_model.fit(X_train, y_next_train)
    rmse = mean_squared_error(y_next_test, reg_model.predict(X_test), squared=False)
    logger.info(f"[{symbol}] Next-day Close RMSE: {rmse:.4f}")
    joblib.dump({'model': reg_model, 'features': feature_list},
                os.path.join(models_dir, f"xgb_close_regressor_{symbol}.pkl"))

    # Multi-day regressors per-horizon -> xgb_close_regressor_t+{h}_{symbol}.pkl
    for h in [h for h in horizons if h >= 1]:
        ym_train = train_df.get(f"{price_col}_t+{h}")
        ym_test  = test_df.get(f"{price_col}_t+{h}")
        if ym_train is None or ym_test is None:
            continue
        m = xgb.XGBRegressor(**cfg.get("xgb_reg_params", {}))
        m.fit(X_train, ym_train)
        rmse_h = mean_squared_error(ym_test, m.predict(X_test), squared=False)
        logger.info(f"[{symbol}] Close t+{h} RMSE: {rmse_h:.4f}")
        joblib.dump({'model': m, 'features': feature_list},
                    os.path.join(models_dir, f"xgb_close_regressor_t+{h}_{symbol}.pkl"))

    # Optional: High/Low t+1
    for label in ("High_t+1","Low_t+1"):
        if label in train_df.columns:
            m = xgb.XGBRegressor(**cfg.get("xgb_reg_params", {}))
            m.fit(X_train, train_df[label])
            rmse_r = mean_squared_error(test_df.get(label), m.predict(X_test), squared=False)
            logger.info(f"[{symbol}] {label} RMSE: {rmse_r:.4f}")
            joblib.dump({'model': m, 'features': feature_list},
                        os.path.join(models_dir, f"xgb_{label}_{symbol}.pkl"))
PY

# ======================================================================
# 2) XGBoost PREDICT
# ======================================================================
XGB_PREDICT="stocks/models/predict_xgboost.py"
backup_and_write "$XGB_PREDICT" PY <<'PY'
#!/usr/bin/env python3
import os
import sys
import numpy as np
import pandas as pd
import joblib
from typing import Union, Dict, Any

from core.config        import load_stocks_config
from core.logging_utils import setup_logging

try:
    from feature_store.feast_client import fetch_stock_features
except Exception:
    fetch_stock_features = None

logger = setup_logging("stocks.predict_xgb")

def _ensure_dataframe(input_data: Union[str, pd.DataFrame]) -> pd.DataFrame:
    if isinstance(input_data, pd.DataFrame):
        return input_data.copy()
    if isinstance(input_data, str) and os.path.exists(input_data):
        try:
            return pd.read_parquet(input_data)
        except Exception:
            return pd.read_csv(input_data)
    raise FileNotFoundError(f"Cannot load features from '{input_data}'")

def predict_xgboost(symbol: str, features_input: Union[str, pd.DataFrame] = None) -> Dict[str, Any]:
    cfg         = load_stocks_config()
    models_dir  = os.path.join(cfg["output_dir"], "models")
    enc_file    = cfg.get("ticker_encoder_file", "ticker_encoder.pkl")
    horizons    = cfg.get("multi_horizon", [1,3,5,7])
    ticker_col  = cfg.get("ticker_column", "Ticker")

    # Features
    if features_input is None:
        if fetch_stock_features is None:
            logger.error("feature_store.feast_client not available; pass features_input.")
            return {}
        try:
            df = fetch_stock_features(symbol)
        except Exception as e:
            logger.error(f"Feast fetch failed for '{symbol}': {e}")
            return {}
    else:
        df = _ensure_dataframe(features_input)

    if df.empty:
        logger.error(f"No features for '{symbol}'")
        return {}

    enc_path = os.path.join(models_dir, enc_file)
    if ticker_col in df.columns and os.path.exists(enc_path):
        try:
            enc = joblib.load(enc_path)
            df[ticker_col] = enc.transform(df[ticker_col])
        except Exception as e:
            logger.warning(f"Ticker encoding failed: {e}")

    result: Dict[str, Any] = {}
    all_files = os.listdir(models_dir) if os.path.exists(models_dir) else []

    # Direction
    dir_fp = os.path.join(models_dir, f"xgb_direction_classifier_{symbol}.pkl")
    if os.path.exists(dir_fp):
        try:
            loaded = joblib.load(dir_fp)
            if isinstance(loaded, dict) and "model" in loaded and "features" in loaded:
                model = loaded["model"]; feats = loaded["features"]
                X = df[feats].values
            else:
                model = loaded; X = df.values
            prob = float(model.predict_proba(X)[:,1][0])
            result["direction"] = "UP" if prob >= 0.5 else "DOWN"
            result["confidence_score"] = prob
        except Exception as e:
            logger.error(f"Direction predict failed: {e}")

    # Multi horizon (discover xgb_close_regressor_t+H_SYMBOL.pkl)
    multi: Dict[str, float] = {}
    for fname in all_files:
        if fname.startswith("xgb_close_regressor_t+") and fname.endswith(f"_{symbol}.pkl"):
            try:
                h = fname.split("_t+")[1].split("_")[0]
                loaded = joblib.load(os.path.join(models_dir, fname))
                if isinstance(loaded, dict) and "model" in loaded and "features" in loaded:
                    model = loaded["model"]; feats = loaded["features"]
                    X = df[feats].values
                else:
                    model = loaded; X = df.values
                val = float(model.predict(X)[0])
                multi[f"{h}d"] = val
                if h == "1":
                    result["next_day_close"] = val
            except Exception as e:
                logger.warning(f"horizon '{fname}' predict failed: {e}")

    if multi:
        # sort by numeric horizon
        result["multi_day_close"] = dict(sorted(multi.items(), key=lambda kv: int(kv[0].replace('d',''))))

    # Optional price range (if trained)
    for rng in ("High_t+1","Low_t+1"):
        path = os.path.join(models_dir, f"xgb_{rng}_{symbol}.pkl")
        if os.path.exists(path):
            try:
                loaded = joblib.load(path)
                if isinstance(loaded, dict) and "model" in loaded and "features" in loaded:
                    model = loaded["model"]; feats = loaded["features"]
                    X = df[feats].values
                else:
                    model = loaded; X = df.values
                prd = float(model.predict(X)[0])
                pr = result.setdefault("price_range", {})
                pr["high" if "High" in rng else "low"] = prd
            except Exception as e:
                logger.warning(f"range '{rng}' predict failed: {e}")

    logger.info(f"XGBoost prediction for '{symbol}': {result}")
    return result

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print("Usage: python -m stocks.models.predict_xgboost <symbol> [<features_path>]")
        sys.exit(1)
    sym = sys.argv[1]
    feat = sys.argv[2] if len(sys.argv) == 3 else None
    out = predict_xgboost(sym, feat)
    print(out if out else "❌ Prediction failed.")
PY

# ======================================================================
# 3) LSTM TRAIN
# ======================================================================
LSTM_TRAIN="stocks/models/train_lstm_model.py"
backup_and_write "$LSTM_TRAIN" PY <<'PY'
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

def time_based_sequence_split(dates, X, y_close, y_dir, y_multi, test_frac=0.2):
    n_seq = len(X)
    split_ix = int(n_seq * (1 - test_frac))
    train_dates = dates[:split_ix]; test_dates = dates[split_ix:]
    if train_dates.max() >= test_dates.min():
        raise RuntimeError("LSTM split leakage")
    return (X[:split_ix], X[split_ix:], y_close[:split_ix], y_close[split_ix:],
            y_dir[:split_ix], y_dir[split_ix:], y_multi[:split_ix], y_multi[split_ix:])

def _load_features(features_dir: str, symbol: str) -> pd.DataFrame:
    sent_fn = f"{symbol}_with_sentiment.parquet"
    orig_fn = f"{symbol}_features.parquet"
    for fn in (sent_fn, orig_fn):
        p = os.path.join(features_dir, fn)
        if os.path.exists(p):
            try:
                return pd.read_parquet(p)
            except Exception:
                return pd.read_csv(p)
    raise FileNotFoundError(f"No feature file for {symbol}")

def _scale_features(X: np.ndarray, scaler_path: str):
    if os.path.exists(scaler_path):
        scaler = joblib.load(scaler_path)
        Xs = scaler.transform(X)
        logger.info(f"Loaded scaler {scaler_path}")
    else:
        scaler = MinMaxScaler()
        Xs = scaler.fit_transform(X)
        joblib.dump(scaler, scaler_path)
        logger.info(f"Saved scaler {scaler_path}")
    return Xs

def _create_sequences(X: np.ndarray, labels: dict, seq_len: int):
    y_close = np.array(labels['close_t+1'])
    y_dir   = np.array(labels['direction'])
    multi_keys = sorted([k for k in labels if k.startswith('close_t+') and k != "close_t+1"])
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
    x = LSTM(units[0], return_sequences=(len(units)>1))(inp)
    x = Dropout(dropout)(x)
    if len(units) > 1:
        x = LSTM(units[1])(x)
        x = Dropout(dropout)(x)

    close_out = Dense(1, name="close_output")(x)
    dir_out   = Dense(1, activation="sigmoid", name="direction_output")(x)
    multi_out = Dense(len(horizons)-1, name="multi_day_output")(x) if len(horizons) > 1 else None

    outputs = [close_out, dir_out] + ([multi_out] if multi_out is not None else [])
    model = Model(inp, outputs)
    model.compile(
        optimizer=Adam(learning_rate=lr),
        loss={"close_output": "mse", "direction_output": "binary_crossentropy", **({"multi_day_output":"mse"} if multi_out is not None else {})},
        metrics={"direction_output": "accuracy"}
    )
    return model

def train_lstm_model(symbol: str):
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

    df = _load_features(features_dir, symbol)
    df = df.sort_values(cfg['date_column']).dropna()
    df = df.astype({col: 'float64' for col in df.select_dtypes(include='int').columns})

    for h in horizons:
        df[f"{price_col}_t+{h}"] = df[price_col].shift(-h)
    df[dir_col] = (df[f"{price_col}_t+1"] > df[price_col]).astype(int)
    df.dropna(inplace=True)

    drop_cols = [cfg['date_column'], price_col, 'Ticker'] + [f"{price_col}_t+{h}" for h in horizons] + [dir_col]
    X_raw = df.drop(columns=drop_cols, errors="ignore").select_dtypes(include=['float64','int64']).values

    labels = {"close_t+1": df[f"{price_col}_t+1"].tolist(), "direction":  df[dir_col].tolist()}
    for h in horizons[1:]:
        labels[f"{price_col}_t+{h}"] = df[f"{price_col}_t+{h}"].tolist()

    scaler_path = os.path.join(model_dir, f"{symbol}_lstm_scaler.save")
    X_scaled    = _scale_features(X_raw, scaler_path)
    X_seq, y_close, y_dir, y_multi = _create_sequences(X_scaled, labels, seq_len)
    dates = df[cfg['date_column']].values[seq_len:]

    X_train, X_test, yc_train, yc_test, yd_train, yd_test, ym_train, ym_test = \
        (lambda a: a)(  # no-op to keep linters calm
            (X_seq[:int(len(X_seq)*(1-cfg.get('test_split',0.2)))],
             X_seq[int(len(X_seq)*(1-cfg.get('test_split',0.2))):],
             y_close[:int(len(y_close)*(1-cfg.get('test_split',0.2)))],
             y_close[int(len(y_close)*(1-cfg.get('test_split',0.2))):],
             y_dir[:int(len(y_dir)*(1-cfg.get('test_split',0.2)))],
             y_dir[int(len(y_dir)*(1-cfg.get('test_split',0.2))):],
             y_multi[:int(len(y_multi)*(1-cfg.get('test_split',0.2)))],
             y_multi[int(len(y_multi)*(1-cfg.get('test_split',0.2))):])
        )

    model = _build_lstm_model(seq_len, X_seq.shape[2], cfg)
    logger.info(f"Training {symbol} LSTM: epochs={epochs}, batch={batch_size}")
    history = model.fit(
        X_train,
        ([yc_train, yd_train] + ([ym_train] if y_multi.shape[1] > 0 else [])),
        validation_data=(X_test, ([yc_test, yd_test] + ([ym_test] if y_multi.shape[1] > 0 else []))),
        epochs=epochs,
        batch_size=batch_size,
        verbose=1
    )

    model_path   = os.path.join(model_dir, f"{symbol}_lstm_model.keras")
    history_path = os.path.join(log_dir,   f"{symbol}_lstm_history.csv")
    model.save(model_path)
    pd.DataFrame(history.history).to_csv(history_path, index=False)
    logger.info(f"Saved LSTM model → {model_path} and history → {history_path}")

if __name__ == "__main__":
    cfg = load_stocks_config()
    for sym in cfg['underlyings']:
        try:
            train_lstm_model(sym)
        except Exception as e:
            logger.error(f"Failed LSTM training for {sym}: {e}")
PY

# ======================================================================
# 4) LSTM PREDICT
# ======================================================================
LSTM_PRED="stocks/models/predict_lstm.py"
backup_and_write "$LSTM_PRED" PY <<'PY'
#!/usr/bin/env python3
import os
import sys
import numpy as np
import pandas as pd
import joblib
from typing import Union, Dict, Any
from keras.models import load_model

from core.config        import load_stocks_config
from core.logging_utils import setup_logging

try:
    from feature_store.feast_client import fetch_stock_features
except Exception:
    fetch_stock_features = None

logger = setup_logging("stocks.predict_lstm")

def _ensure_dataframe(input_data: Union[str, pd.DataFrame]) -> pd.DataFrame:
    if isinstance(input_data, pd.DataFrame):
        return input_data.copy()
    if isinstance(input_data, str) and os.path.exists(input_data):
        try:
            return pd.read_parquet(input_data)
        except Exception:
            return pd.read_csv(input_data)
    raise FileNotFoundError(f"Cannot load features from '{input_data}'")

def predict_lstm(symbol: str, features_input: Union[str, pd.DataFrame] = None) -> Union[Dict[str, Any], None]:
    cfg        = load_stocks_config()
    seq_len    = cfg["lstm_params"]["window_length"]
    price_col  = cfg["price_column"]
    dir_col    = cfg["direction_column"]
    horizons   = cfg["multi_horizon"]

    models_dir = os.path.join(cfg["output_dir"], "models")
    model_file = os.path.join(models_dir, f"{symbol}_lstm_model.keras")
    scaler_file = os.path.join(models_dir, f"{symbol}_lstm_scaler.save")

    if not os.path.exists(model_file) or not os.path.exists(scaler_file):
        logger.error(f"Missing model or scaler for '{symbol}'")
        return None

    try:
        model = load_model(model_file)
        scaler = joblib.load(scaler_file)
    except Exception as e:
        logger.error(f"Load model/scaler failed: {e}")
        return None

    if features_input is None:
        if fetch_stock_features is None:
            logger.error("feature_store.feast_client not available; pass features_input.")
            return None
        try:
            df = fetch_stock_features(symbol)
        except Exception as e:
            logger.error(f"Feast fetch failed: {e}")
            return None
    else:
        df = _ensure_dataframe(features_input)

    if df.shape[0] < seq_len:
        logger.error(f"Not enough rows for LSTM prediction: have {df.shape[0]}, need {seq_len}")
        return None

    # Exclude non-feature cols
    exclude = {cfg["date_column"], price_col, dir_col}
    exclude |= {f"{price_col}_t+{h}" for h in horizons}
    exclude.add(cfg.get("ticker_column","Ticker"))
    feature_cols = [c for c in df.columns if c not in exclude and pd.api.types.is_numeric_dtype(df[c])]
    if not feature_cols:
        logger.error("No usable numeric feature columns.")
        return None

    X = scaler.transform(df[feature_cols])
    X_window = np.expand_dims(X[-seq_len:], axis=0)

    try:
        outputs = model.predict(X_window)
        if isinstance(outputs, list):
            if len(outputs) == 3:
                close_pred, dir_pred, multi_pred = outputs
            elif len(outputs) == 2:
                close_pred, dir_pred = outputs; multi_pred = None
            else:
                logger.error(f"Unexpected outputs len={len(outputs)}")
                return None
        else:
            logger.error("Unexpected outputs type")
            return None

        cp = float(close_pred[0][0])
        dp = float(dir_pred[0][0])
        direction = "UP" if dp >= 0.5 else "DOWN"

        result = {
            "next_day_close": cp,
            "direction": direction,
            "confidence_score": dp
        }
        if multi_pred is not None and len(horizons) > 1:
            result["multi_day_close"] = {f"{h}d": float(multi_pred[0][i]) for i, h in enumerate(horizons[1:])}
        logger.info(f"LSTM prediction for '{symbol}': {result}")
        return result
    except Exception as e:
        logger.error(f"LSTM predict failed: {e}")
        return None

if __name__ == "__main__":
    if len(sys.argv) not in (2,3):
        print("Usage: python -m stocks.models.predict_lstm <symbol> [<features_path>]")
        sys.exit(1)
    sym = sys.argv[1]
    feat = sys.argv[2] if len(sys.argv)==3 else None
    out = predict_lstm(sym, feat)
    print(out if out else "❌ Prediction failed.")
PY

# ======================================================================
# 5) TRANSFORMER TRAIN
# ======================================================================
TR_TRAIN="stocks/models/train_transformer_model.py"
backup_and_write "$TR_TRAIN" PY <<'PY'
import os
import numpy as np
import pandas as pd
import joblib
from keras.models import Model
from keras.layers import Input, MultiHeadAttention, Dropout, LayerNormalization, Dense, GlobalAveragePooling1D
from keras.optimizers import Adam
from sklearn.preprocessing import MinMaxScaler
from keras.losses import MeanSquaredError, BinaryCrossentropy

from core.config        import load_stocks_config
from core.logging_utils import setup_logging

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
        Xs     = scaler.transform(X)
        logger.info(f"Loaded scaler from {scaler_path}")
    else:
        scaler = MinMaxScaler()
        Xs     = scaler.fit_transform(X)
        joblib.dump(scaler, scaler_path)
        logger.info(f"Fitted & saved new scaler to {scaler_path}")
    return Xs

def time_based_sequence_split(dates: np.ndarray, X: np.ndarray, y_close: np.ndarray, y_dir: np.ndarray, y_multi: np.ndarray, test_frac: float = 0.2):
    n_seq   = len(X)
    split_i = int(n_seq * (1 - test_frac))
    train_dates = dates[:split_i]; test_dates  = dates[split_i:]
    if train_dates.max() >= test_dates.min():
        raise RuntimeError("Transformer split leakage")
    return (X[:split_i],   X[split_i:], y_close[:split_i], y_close[split_i:], y_dir[:split_i], y_dir[split_i:], y_multi[:split_i], y_multi[split_i:])

def _create_sequences(X: np.ndarray, labels: dict, seq_len: int):
    y_close = np.array(labels['close_t+1'])
    y_dir   = np.array(labels['direction'])
    multi_keys = sorted([k for k in labels if k.startswith('close_t+') and k != "close_t+1"])
    y_multi = np.vstack([labels[k] for k in multi_keys]).T if multi_keys else np.empty((len(y_close), 0))
    Xs, yc, yd, ym = [], [], [], []
    for i in range(seq_len, len(X)):
        Xs.append(X[i - seq_len : i])
        yc.append(y_close[i])
        yd.append(y_dir[i])
        ym.append(y_multi[i] if multi_keys else [])
    return np.array(Xs), np.array(yc), np.array(yd), np.array(ym)

def _build_transformer(seq_len: int, n_features: int, num_multi: int, cfg: dict) -> Model:
    num_heads = cfg.get("num_heads", 4)
    key_dim   = cfg.get("key_dim", 16)
    ff_dim    = cfg.get("ff_dim", 64)
    drop_rate = cfg.get("dropout_rate", 0.2)
    lr        = cfg.get("learning_rate", 1e-4)

    inp  = Input(shape=(seq_len, n_features), name="transformer_input")
    attn = MultiHeadAttention(num_heads=num_heads, key_dim=key_dim)(inp, inp)
    attn = Dropout(drop_rate)(attn)
    out1 = LayerNormalization(epsilon=1e-6)(inp + attn)

    ff   = Dense(ff_dim, activation="relu")(out1)
    ff   = Dense(n_features)(ff)
    ff   = Dropout(drop_rate)(ff)
    out2 = LayerNormalization(epsilon=1e-6)(out1 + ff)

    pooled    = GlobalAveragePooling1D()(out2)
    close_out = Dense(1, name="close_output")(pooled)
    dir_out   = Dense(1, activation="sigmoid", name="direction_output")(pooled)
    multi_out = Dense(num_multi, name="multi_day_output")(pooled) if num_multi > 0 else None

    outputs = [close_out, dir_out] + ([multi_out] if num_multi > 0 else [])
    losses  = {"close_output": MeanSquaredError(), "direction_output": BinaryCrossentropy()}
    if num_multi > 0:
        losses["multi_day_output"] = MeanSquaredError()

    model = Model(inputs=inp, outputs=outputs)
    model.compile(optimizer=Adam(learning_rate=lr), loss=losses, metrics={"direction_output": "accuracy"})
    return model

def train_transformer_model(symbol: str):
    cfg          = load_stocks_config()
    base         = cfg["output_dir"]
    features_dir = os.path.join(base, "features")
    models_dir   = os.path.join(base, "models")
    os.makedirs(models_dir, exist_ok=True)

    sent_fn = f"{symbol}_with_sentiment.parquet"
    feat_fn = f"{symbol}_features.parquet"
    candidates = [fn for fn in (sent_fn, feat_fn) if os.path.exists(os.path.join(features_dir, fn))]
    if not candidates:
        raise FileNotFoundError(f"No feature file for {symbol} in {features_dir}")
    chosen = sorted(candidates)[-1]
    feats_path = os.path.join(features_dir, chosen)
    logger.info(f"Loading features for {symbol} from {chosen}")

    df = _load_data(feats_path)
    df = df.sort_values(cfg["date_column"]).dropna()
    df = df.astype({col: 'float64' for col in df.select_dtypes(include='int').columns})

    price_col = cfg["price_column"]
    dir_col   = cfg["direction_column"]
    horizons  = cfg["multi_horizon"]

    for h in horizons:
        df[f"{price_col}_t+{h}"] = df[price_col].shift(-h)
    df[dir_col] = (df[f"{price_col}_t+1"] > df[price_col]).astype(int)
    df.dropna(inplace=True)

    drop_cols = [cfg["date_column"], price_col, dir_col, "Ticker"] + [f"{price_col}_t+{h}" for h in horizons]
    X_raw = df.drop(columns=drop_cols, errors="ignore").select_dtypes(include=["float64", "int64"]).values

    labels = {"close_t+1": df[f"{price_col}_t+1"].tolist(), "direction":  df[dir_col].tolist()}
    for h in horizons[1:]:
        labels[f"{price_col}_t+{h}"] = df[f"{price_col}_t+{h}"].tolist()

    scaler_path = os.path.join(models_dir, f"{symbol}_transformer_scaler.pkl")
    Xs = _scale_features(X_raw, scaler_path)

    seq_len      = cfg["transformer_params"]["window_length"]
    X_seq, y_close, y_dir, y_multi = _create_sequences(Xs, labels, seq_len)

    dates = df[cfg["date_column"]].values[seq_len:]
    test_frac = cfg.get("test_split", 0.2)
    X_train, X_test, yc_train, yc_test, yd_train, yd_test, ym_train, ym_test = \
        (lambda a: a)(
            (X_seq[:int(len(X_seq)*(1-test_frac))], X_seq[int(len(X_seq)*(1-test_frac)):],
             y_close[:int(len(y_close)*(1-test_frac))], y_close[int(len(y_close)*(1-test_frac)):],
             y_dir[:int(len(y_dir)*(1-test_frac))], y_dir[int(len(y_dir)*(1-test_frac)):],
             y_multi[:int(len(y_multi)*(1-test_frac))], y_multi[int(len(y_multi)*(1-test_frac)):])
        )

    num_multi = y_multi.shape[1]
    model = _build_transformer(seq_len, X_seq.shape[2], num_multi, cfg["transformer_params"])
    history = model.fit(
        X_train,
        ([yc_train, yd_train] + ([ym_train] if num_multi > 0 else [])),
        validation_data=(X_test, ([yc_test, yd_test] + ([ym_test] if num_multi > 0 else []))),
        epochs=cfg["transformer_params"]["epochs"],
        batch_size=cfg["transformer_params"]["batch_size"],
        verbose=1
    )

    model_path = os.path.join(models_dir, f"{symbol}_transformer_model.keras")
    hist_path  = os.path.join(models_dir, f"{symbol}_transformer_history.csv")
    model.save(model_path)
    pd.DataFrame(history.history).to_csv(hist_path, index=False)
    logger.info(f"Transformer model & history saved for '{symbol}'")
PY

# ======================================================================
# 6) TRANSFORMER PREDICT
# ======================================================================
TR_PRED="stocks/models/predict_transformer.py"
backup_and_write "$TR_PRED" PY <<'PY'
#!/usr/bin/env python3
import os
import sys
import numpy as np
import pandas as pd
import joblib
from typing import Union, Dict, Any
from keras.models import load_model

from core.config        import load_stocks_config
from core.logging_utils import setup_logging

try:
    from feature_store.feast_client import fetch_stock_features
except Exception:
    fetch_stock_features = None

logger = setup_logging("stocks.predict_transformer")

def _ensure_dataframe(input_data: Union[str, pd.DataFrame]) -> pd.DataFrame:
    if isinstance(input_data, pd.DataFrame):
        return input_data.copy()
    if isinstance(input_data, str) and os.path.exists(input_data):
        try:
            return pd.read_parquet(input_data)
        except Exception:
            return pd.read_csv(input_data)
    raise FileNotFoundError(f"Cannot load features from '{input_data}'")

def predict_transformer(symbol: str, features_input: Union[str, pd.DataFrame] = None) -> Union[Dict[str, Any], None]:
    cfg        = load_stocks_config()
    seq_len    = cfg["transformer_params"]["window_length"]
    price_col  = cfg["price_column"]
    dir_col    = cfg["direction_column"]
    horizons   = cfg["multi_horizon"]

    models_dir = os.path.join(cfg["output_dir"], "models")
    model_file = None
    for ext in (".keras", ".h5"):
        cand = os.path.join(models_dir, f"{symbol}_transformer_model{ext}")
        if os.path.exists(cand):
            model_file = cand; break
    scaler_file = os.path.join(models_dir, f"{symbol}_transformer_scaler.pkl")

    if not model_file or not os.path.exists(scaler_file):
        logger.error(f"Missing model or scaler for '{symbol}'")
        return None

    try:
        model  = load_model(model_file)
        scaler = joblib.load(scaler_file)
    except Exception as e:
        logger.error(f"Load Transformer model/scaler failed: {e}")
        return None

    if features_input is None:
        if fetch_stock_features is None:
            logger.error("feature_store.feast_client not available; pass features_input.")
            return None
        try:
            df = fetch_stock_features(symbol)
        except Exception as e:
            logger.error(f"Feast fetch failed: {e}")
            return None
    else:
        df = _ensure_dataframe(features_input)

    if df is None or df.empty:
        logger.error(f"No feature data available for '{symbol}'")
        return None

    df = df.sort_values(cfg["date_column"]).dropna()
    drop_cols = {cfg["date_column"], price_col, dir_col}
    drop_cols |= {f"{price_col}_t+{h}" for h in horizons}
    feature_cols = [c for c in df.columns if c not in drop_cols]
    X_raw = df[feature_cols].values

    try:
        X_scaled = scaler.transform(X_raw)
    except Exception as e:
        logger.error(f"Scale features failed: {e}")
        return None

    if len(X_scaled) < seq_len:
        logger.error(f"Not enough data for Transformer prediction: have {len(X_scaled)}, need {seq_len}")
        return None

    X_window = np.expand_dims(X_scaled[-seq_len:], axis=0)

    try:
        outputs = model.predict(X_window)
        if len(outputs) == 3:
            close_pred, dir_pred, multi_pred = outputs
        elif len(outputs) == 2:
            close_pred, dir_pred = outputs; multi_pred=None
        else:
            logger.error(f"Unexpected outputs: {len(outputs)}")
            return None

        cp = float(close_pred[0][0])
        dp = float(dir_pred[0][0])
        direction = "UP" if dp >= 0.5 else "DOWN"

        res = {"next_day_close": cp, "direction": direction, "confidence_score": dp}
        if multi_pred is not None and len(horizons) > 1:
            res["multi_day_close"] = {f"{h}d": float(multi_pred[0][i]) for i, h in enumerate(horizons[1:])}
        logger.info(f"Transformer prediction for '{symbol}': {res}")
        return res
    except Exception as e:
        logger.error(f"Transformer predict failed: {e}")
        return None

if __name__ == "__main__":
    if len(sys.argv) not in (2,3):
        print("Usage: python -m stocks.models.predict_transformer <symbol> [<features_path>]")
        sys.exit(1)
    sym = sys.argv[1]
    feat = sys.argv[2] if len(sys.argv)==3 else None
    out = predict_transformer(sym, feat)
    print(out if out else "❌ Prediction failed.")
PY

echo "[stoxy] DONE. All targeted files patched in-place."
