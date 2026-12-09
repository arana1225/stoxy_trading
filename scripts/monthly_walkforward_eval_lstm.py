#!/usr/bin/env python3
"""
Monthly Walk-Forward Evaluation for LSTM models with strict guards.
"""

import os
import json
import numpy as np
import pandas as pd
from keras.models import load_model
import joblib

from core.config import load_stocks_config
from core.logging_utils import setup_logging
from services.learning.time_splits import monthly_walkforward_windows, normalize_naive_dates
from services.learning.eval_metrics import accuracy, balanced_accuracy, rmse, mape, calib_bins
from services.learning.test_diagnostics import compute_label_stats, baselines, confusion, shuffle_check
from services.learning.leakage_guard import check_accuracy_sanity

logger = setup_logging("offline.monthly_walkforward_lstm")

def _load_data(symbol, cfg):
    base = cfg["output_dir"]
    models_dir = os.path.join(base, "models")
    feats_file = os.path.join(models_dir, f"{symbol}_lstm_features.npy")
    scaler_file = os.path.join(models_dir, f"{symbol}_lstm_scaler.save")
    model_file = os.path.join(models_dir, f"{symbol}_lstm_model.keras")

    if not all(os.path.exists(p) for p in [feats_file, scaler_file, model_file]):
        raise FileNotFoundError(f"LSTM files missing for {symbol}")

    features = np.load(feats_file, allow_pickle=True).tolist()
    scaler = joblib.load(scaler_file)
    model = load_model(model_file)
    return model, scaler, features

def _prep_sequences(df, feature_cols, scaler, seq_len, horizons, cfg):
    price, dirc = cfg["price_column"], cfg["direction_column"]
    for h in horizons:
        df[f"{price}_t+{h}"] = df[price].shift(-h)
    df[dirc] = (df[f"{price}_t+1"] > df[price]).astype(int)
    df = df.dropna().copy()

    X = scaler.transform(df[feature_cols].values)
    y_close = df[f"{price}_t+1"].values
    y_dir = df[dirc].values
    y_multi = np.vstack([df[f"{price}_t+{h}"].values for h in horizons[1:]]).T

    Xs, yc, yd, ym = [], [], [], []
    for i in range(seq_len, len(X)):
        Xs.append(X[i-seq_len:i])
        yc.append(y_close[i])
        yd.append(y_dir[i])
        ym.append(y_multi[i])
    return np.array(Xs), np.array(yc), np.array(yd), np.array(ym), df[cfg["date_column"]].values[seq_len:]

def main():
    cfg = load_stocks_config()
    base, date_col = cfg["output_dir"], cfg["date_column"]
    seq_len, horizons = cfg["lstm_params"]["window_length"], cfg["multi_horizon"]

    FROM, TO = os.environ.get("FROM", "2021-01-01"), os.environ.get("TO", "2024-06-01")
    SHORT, EMB = int(os.environ.get("SHORT_TRAIN_MONTHS", "36")), int(os.environ.get("EMBARGO_DAYS", "5"))
    SYMS = os.environ.get("SYMBOLS", "")
    symbols = SYMS.split(",") if SYMS.strip() else cfg["underlyings"]

    rows = []
    for sym in symbols:
        try:
            model, scaler, feats = _load_data(sym, cfg)

            # Load feature parquet
            feat_dir = os.path.join(base, "features")
            fpath = os.path.join(feat_dir, f"{sym}_features.parquet")
            if not os.path.exists(fpath):
                raise FileNotFoundError(f"No features for {sym}")
            df = pd.read_parquet(fpath).dropna().sort_values(date_col)
            df[date_col] = normalize_naive_dates(df[date_col])

            Xs, yc, yd, ym, dates = _prep_sequences(df, feats, scaler, seq_len, horizons, cfg)

            wins = monthly_walkforward_windows(dates, FROM, TO, short_train_months=SHORT)
            for tr_start, tr_end, te_start, te_end, regime in wins:
                tr_mask = (dates >= tr_start) & (dates <= tr_end)
                te_mask = (dates >= te_start) & (dates <= te_end)

                if tr_mask.sum() < 50 or te_mask.sum() < 20:
                    continue

                X_train, X_test = Xs[tr_mask], Xs[te_mask]
                yc_train, yc_test = yc[tr_mask], yc[te_mask]
                yd_train, yd_test = yd[tr_mask], yd[te_mask]
                ym_train, ym_test = ym[tr_mask], ym[te_mask]

                preds = model.predict(X_test)
                close_pred, dir_pred, multi_pred = preds

                dp = dir_pred.flatten()
                yhat = (dp >= 0.5).astype(int)

                dir_acc = accuracy(yd_test, yhat)
                dir_bacc = balanced_accuracy(yd_test, yhat)
                check_accuracy_sanity(dir_acc, threshold=0.95)

                logger.info(f"{sym} {regime}: acc={dir_acc:.3f}, bacc={dir_bacc:.3f}, stats={compute_label_stats(yd_test)}")

                out = {
                    "symbol": sym, "model": "lstm", "regime": regime,
                    "train_start": str(tr_start.date()), "train_end": str(tr_end.date()),
                    "test_start": str(te_start.date()), "test_end": str(te_end.date()),
                    "dir_acc": float(dir_acc), "dir_bal_acc": float(dir_bacc),
                    **calib_bins(yd_test, dp)
                }

                for i, h in enumerate(horizons[1:]):
                    out[f"{h}d_rmse"] = rmse(ym_test[:, i], multi_pred[:, i])
                    out[f"{h}d_mape"] = mape(ym_test[:, i], multi_pred[:, i])

                rows.append(out)

        except Exception as e:
            logger.error(f"{sym}: {e}")

    out_dir = os.path.join("output", "monthly_walkforward")
    os.makedirs(out_dir, exist_ok=True)
    pd.DataFrame(rows).to_csv(os.path.join(out_dir, "metrics_lstm.csv"), index=False)
    with open(os.path.join(out_dir, "metrics_lstm.json"), "w") as f:
        json.dump(rows, f, indent=2)

    logger.info(f"✅ LSTM monthly walk-forward complete: {len(rows)} rows.")

if __name__ == "__main__":
    main()
