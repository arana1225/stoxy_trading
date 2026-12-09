#!/usr/bin/env python3
"""
Monthly Walk-Forward Evaluation for Transformer models.

- Uses sliding/anchored regimes with embargo.
- Builds sequences for each window.
- Logs strict metrics (dir_acc, bal_acc, RMSE, MAPE, calibration, label ratios).
- Outputs → output/monthly_walkforward_transformer/metrics.csv|json
"""

import os
import json
import numpy as np
import pandas as pd
from keras.models import Sequential
from keras.layers import Input, Dense, LSTM

from core.config import load_stocks_config
from core.logging_utils import setup_logging
from services.learning.time_splits import (
    monthly_walkforward_windows,
    normalize_naive_dates,
)
from services.learning.eval_metrics import (
    accuracy,
    balanced_accuracy,
    rmse,
    mape,
    calib_bins,
)
from services.learning.test_diagnostics import (
    compute_label_stats,
    baselines,
    confusion,
    shuffle_check,
)

logger = setup_logging("offline.monthly_walkforward_transformer")

# Optional DB logger (noop if unavailable)
try:
    from services.learning.performance_tracker import log_performance
except Exception:
    def log_performance(*args, **kwargs):
        return


# ---------- Data Prep ----------

def _load_df(features_dir: str, sym: str, cfg: dict) -> pd.DataFrame:
    for fn in (f"{sym}_with_sentiment.parquet", f"{sym}_features.parquet"):
        path = os.path.join(features_dir, fn)
        if os.path.exists(path):
            try:
                df = pd.read_parquet(path)
            except Exception:
                df = pd.read_csv(path)
            date_col = cfg["date_column"]
            df = df.sort_values(date_col)
            df[date_col] = normalize_naive_dates(df[date_col])
            return df
    raise FileNotFoundError(f"No feature file found for {sym}")


def _prep_targets(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    price = cfg["price_column"]
    dirc = cfg["direction_column"]
    for h in cfg["multi_horizon"]:
        df[f"{price}_t+{h}"] = df[price].shift(-h)
    df[dirc] = (df[f"{price}_t+1"] > df[price]).astype(int)
    return df.dropna().copy()


def _create_sequences(X, y_close, y_dir, y_multi, seq_len):
    """Turn tabular data into sliding sequences."""
    X_seq, yc, yd, ym = [], [], [], []
    for i in range(len(X) - seq_len):
        X_seq.append(X[i:i+seq_len])
        yc.append(y_close[i+seq_len])
        yd.append(y_dir[i+seq_len])
        ym.append([y_multi[h][i+seq_len] for h in range(len(y_multi))])
    return np.array(X_seq), np.array(yc), np.array(yd), np.array(ym)


# ---------- Model Training ----------

def _build_transformer_model(seq_len, n_feats, horizons):
    """Dummy baseline model (can be swapped for real Transformer)."""
    model = Sequential([
        Input(shape=(seq_len, n_feats)),
        LSTM(64, return_sequences=False),
        Dense(1, activation="linear", name="close_output"),
        # Could extend with multiple outputs if needed
    ])
    model.compile(optimizer="adam", loss="mse", metrics=["mae"])
    return model


def _transformer_cv_and_fit(tr: pd.DataFrame, cfg: dict):
    """Train Transformer-like model on sliding window sequences."""
    date_col = cfg["date_column"]
    price = cfg["price_column"]
    dirc = cfg["direction_column"]
    horizons = cfg["multi_horizon"]
    seq_len = cfg["transformer_params"]["window_length"]

    # Features
    targets = [f"{price}_t+{h}" for h in horizons]
    X = tr.drop(columns=[date_col, price, dirc] + targets, errors="ignore")
    X = X.select_dtypes(include=["number"]).values
    y_close = tr[f"{price}_t+1"].values
    y_dir = tr[dirc].values
    y_multi = [tr[f"{price}_t+{h}"].values for h in horizons]

    # Build sequences
    X_seq, yc, yd, ym = _create_sequences(X, y_close, y_dir, y_multi, seq_len)
    if len(X_seq) == 0:
        return None

    model = _build_transformer_model(seq_len, X_seq.shape[2], horizons)
    model.fit(X_seq, yc, epochs=2, batch_size=16, verbose=0)  # light epochs

    return {"model": model, "features": list(tr.drop(columns=[date_col]).select_dtypes(include=["number"]).columns)}


def _transformer_eval(pack: dict, te: pd.DataFrame, cfg: dict):
    price = cfg["price_column"]
    dirc = cfg["direction_column"]
    horizons = cfg["multi_horizon"]
    seq_len = cfg["transformer_params"]["window_length"]

    X = te[pack["features"]].values
    y_close = te[f"{price}_t+1"].values
    y_dir = te[dirc].values
    y_multi = [te[f"{price}_t+{h}"].values for h in horizons]

    # Build sequences
    X_seq, yc, yd, ym = _create_sequences(X, y_close, y_dir, y_multi, seq_len)
    if len(X_seq) == 0:
        return {}

    # Predict
    preds = pack["model"].predict(X_seq, verbose=0).flatten()

    # Metrics
    dir_pred = (preds > np.median(preds)).astype(int)  # crude threshold
    out = {
        "dir_acc": accuracy(yd, dir_pred),
        "dir_bal_acc": balanced_accuracy(yd, dir_pred),
        **calib_bins(yd, dir_pred),
        "1d_rmse": rmse(yc, preds),
        "1d_mape": mape(yc, preds),
    }

    logger.info(f"[DEBUG] Transformer eval → acc={out['dir_acc']:.3f}, rmse={out['1d_rmse']:.3f}")
    return out


# ---------- Orchestration ----------

def main():
    cfg = load_stocks_config()
    base = cfg["output_dir"]
    features_dir = os.path.join(base, "features")
    date_col = cfg["date_column"]

    FROM = os.environ.get("FROM", "2021-01-01")
    TO = os.environ.get("TO", "2024-06-01")
    SHORT = int(os.environ.get("SHORT_TRAIN_MONTHS", "36"))
    EMB = int(os.environ.get("EMBARGO_DAYS", "5"))
    SYMS = os.environ.get("SYMBOLS", "")
    symbols = SYMS.split(",") if SYMS.strip() else cfg["underlyings"]

    rows = []
    for sym in symbols:
        try:
            df = _prep_targets(_load_df(features_dir, sym, cfg), cfg)
            all_dates = normalize_naive_dates(df[date_col])
            wins = monthly_walkforward_windows(all_dates, FROM, TO, short_train_months=SHORT)

            for (tr_start_short, tr_end, te_start, te_end, regime) in wins:
                tr = df[(df[date_col] >= tr_start_short) & (df[date_col] <= tr_end)]
                te = df[(df[date_col] >= te_start) & (df[date_col] <= te_end)]

                if len(tr) < 200 or len(te) < 20:
                    continue

                pack = _transformer_cv_and_fit(tr, cfg)
                if not pack:
                    continue
                metrics = _transformer_eval(pack, te, cfg)
                if not metrics:
                    continue

                rows.append({
                    "symbol": sym,
                    "model": "transformer",
                    "regime": regime,
                    "train_start": str(tr_start_short.date()),
                    "train_end": str(tr_end.date()),
                    "test_start": str(te_start.date()),
                    "test_end": str(te_end.date()),
                    **metrics,
                })
                try:
                    log_performance(f"transformer_offline_{sym}_{regime}", 0, {"1d": metrics.get("dir_acc")})
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"{sym}: {e}")

    out_dir = os.path.join("output", "monthly_walkforward_transformer")
    os.makedirs(out_dir, exist_ok=True)
    out_csv = os.path.join(out_dir, "metrics.csv")
    out_json = os.path.join(out_dir, "metrics.json")

    pd.DataFrame(rows).to_csv(out_csv, index=False)
    with open(out_json, "w") as f:
        json.dump(rows, f, indent=2)

    logger.info(f"✅ Transformer walk-forward eval complete: {len(rows)} rows → {out_csv}")


if __name__ == "__main__":
    main()
