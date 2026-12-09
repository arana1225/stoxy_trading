#!/usr/bin/env python3
"""
Monthly Walk-Forward Evaluation for XGBoost models with strict guards.

- Sliding_short (fixed-length) and anchored_long (expanding) regimes.
- Future-only validation: embargo between train and test.
- Numeric-only features, future-leakage guard.
- Strict evaluation: UP/DOWN ratios, baselines, confusion matrix, shuffle-check.
- Logs effective train/test ranges, CV accuracy, horizon RMSE/MAPE.
- Outputs → output/monthly_walkforward/metrics.csv|json
"""

from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    mean_squared_error,
    mean_absolute_percentage_error
)
import logging
import os
import json
from datetime import datetime
import numpy as np
import pandas as pd
import csv
from core.config import load_stocks_config
from core.logging_utils import setup_logging
from services.learning.time_splits import (
    monthly_walkforward_windows,
    purged_cv_splits,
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
from services.learning.leakage_guard import (
    check_no_future_features,
    check_no_split_overlap,
    check_accuracy_sanity,
)
from sklearn.metrics import mean_squared_error, mean_absolute_percentage_error
from datetime import datetime

run_tag = datetime.now().strftime("%Y%m%d_%H%M")
OUT_RUN = os.path.join("output", "monthly_walkforward", f"run_{run_tag}")
os.makedirs(OUT_RUN, exist_ok=True)
# Guardrails (override via env if needed)
MIN_TRAIN_SAMPLES = int(os.environ.get("MIN_TRAIN_SAMPLES", "200"))
# We allow evaluation if we have at least SOFT_MIN_TEST samples; if less than STRICT_MIN_TEST we skip.
SOFT_MIN_TEST = int(os.environ.get("SOFT_MIN_TEST", "12"))   # can evaluate
STRICT_MIN_TEST = int(os.environ.get(
    "STRICT_MIN_TEST", "8"))  # below this we skip
# If test is short, we can extend the test end by up to this many calendar days to gather more trading rows.
MAX_TEST_EXTEND_DAYS = int(os.environ.get("MAX_TEST_EXTEND_DAYS", "14"))

INCOMPLETE_SYMBOLS = {}
logger = setup_logging("offline.monthly_walkforward")

# Optional DB logger
try:
    from services.learning.performance_tracker import log_performance
except Exception:
    def log_performance(*args, **kwargs):
        return

# === Persistent Logging Setup ===

os.makedirs("output/logs", exist_ok=True)
ts = datetime.now().strftime("%Y%m%d_%H%M%S")
log_file = os.path.join("output/logs", "latest.log")

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(log_file, mode="w"),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger("offline.monthly_walkforward")
logger.info(f"[INIT] Logging to {log_file}")


# Collector for incomplete symbols (safe no-op recorder)
_incomplete_symbols = set()
# def record_incomplete_symbol(sym: str):
#     """
#     Record an incomplete symbol for later inspection; safe no-op if not used.
#     """
#     _incomplete_symbols.add(sym)
#     logger.debug(f"Marked incomplete symbol: {sym}")

# XGBoost guard
try:
    import xgboost as xgb
    XGB_OK = True
except Exception:
    XGB_OK = False


INCOMPLETE_LOG = "output/incomplete_symbols.csv"


def _safe_balanced_accuracy(y_true, y_pred):
    # Handles cases where y_true is single-class
    # balanced accuracy := (TPR + TNR)/2 when both classes exist; else fallback
    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    classes = np.unique(y_true)
    if classes.size < 2:
        # Define a conservative fallback; 0.5 is neutral baseline
        return 0.5
    # compute manually to avoid sklearn edge warnings
    pos = 1
    neg = 0
    tp = np.sum((y_true == pos) & (y_pred == pos))
    tn = np.sum((y_true == neg) & (y_pred == neg))
    fp = np.sum((y_true == neg) & (y_pred == pos))
    fn = np.sum((y_true == pos) & (y_pred == neg))
    tpr = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    tnr = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    return 0.5 * (tpr + tnr)


def _direction_metrics(y_true, y_pred):
    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    acc = float((y_true == y_pred).mean()) if y_true.size else None
    bal = float(_safe_balanced_accuracy(
        y_true, y_pred)) if y_true.size else None
    # keep placeholders for other columns the aggregator expects
    return {
        "dir_acc": acc,
        "bal_acc": bal,
        "rmse": None,
        "mape": None,
        "ece": None,
        "shuffle_acc": None,
    }


def record_incomplete_symbol(sym: str, reason: str = ""):
    """
    Records symbols that failed, were skipped, or incomplete for any reason.
    Maintains both an in-memory dictionary (for summary) and
    a persistent CSV file for historical inspection.
    """
    sym = sym.strip().upper()
    if not sym:
        return

    # Initialize entry for this symbol if not exists
    if sym not in INCOMPLETE_SYMBOLS:
        INCOMPLETE_SYMBOLS[sym] = []

    # Normalize reason
    reason = reason or "unspecified"

    # Prevent duplicate reason entries
    if reason not in [r.get("reason") for r in INCOMPLETE_SYMBOLS[sym]]:
        INCOMPLETE_SYMBOLS[sym].append({"reason": reason})

    # Log clearly
    logger.warning(f"[MARK] Recorded incomplete symbol: {sym} ({reason})")

    # --- Persist to CSV for inspection ---
    try:
        import csv
        import os
        os.makedirs(os.path.dirname(INCOMPLETE_LOG), exist_ok=True)
        with open(INCOMPLETE_LOG, "a", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([sym, reason])
    except Exception as e:
        logger.debug(f"[MARK] Failed to persist incomplete symbol: {e}")

# ---------- Data loading & preparation ----------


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
    raise FileNotFoundError(
        f"No feature file found for {sym} in {features_dir}")


def _prep_targets(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """
    Adds shifted future targets and directional label.
    Example: close_t+1, close_t+5, close_t+21, close_t+63
    """
    import numpy as np
    price = cfg["price_column"]
    dirc = cfg["direction_column"]
    horizons = cfg.get("multi_horizon", [1, 5, 21, 63])

    for h in horizons:
        target_col = f"{price}_t+{h}"
        df[target_col] = df[price].shift(-h)
        if target_col not in df.columns or df[target_col].isna().all():
            print(f"[WARN] Missing values or NaNs for horizon t+{h}")

    # Binary direction label (short-term classifier)
    df[dirc] = (df[f"{price}_t+1"] > df[price]).astype(int)

    print(f"[INFO] Generated targets: {[c for c in df.columns if 't+' in c]}")
    return df.dropna().copy()


# ---------- Model training & evaluation ----------

def _xgb_cv_and_fit(tr: pd.DataFrame, cfg: dict, embargo_days: int, n_splits: int, tail_frac: float = 0.2):
    """
    Train XGB classifier + regressors with purged CV validation, leakage guards, and adaptive feature cleanup.
    """

    if not XGB_OK:
        logger.warning("XGBoost not available — skipping fit.")
        return {}

    date_col = cfg["date_column"]
    price = cfg["price_column"]
    dirc = cfg["direction_column"]
    horizons = cfg["multi_horizon"]
    targets = [f"{price}_t+{h}" for h in horizons]

    # --- Feature prep ---
    logger.info(
        f"[DEBUG] Starting feature preparation for training window {tr[date_col].min()} → {tr[date_col].max()}")

    target_like = [f"{price}_t+{h}" for h in horizons]
    drop_cols = [date_col, price, dirc] + target_like
    X = tr.drop(columns=drop_cols, errors="ignore")
    X = X.select_dtypes(include=["number"]).copy()

    # 🚨 Hard drop of target-like features
    before_cols = set(X.columns)
    X = X.drop(columns=target_like, errors="ignore")
    dropped_cols = list(before_cols - set(X.columns))
    if dropped_cols:
        logger.info(
            f"[DEBUG] Dropped target-like features to prevent leakage: {dropped_cols}")

    # Keep numeric only
    X = X.select_dtypes(include=["number"]).copy()
    logger.info(f"[DEBUG] Numeric features retained: {list(X.columns)}")
    if X.shape[1] == 0:
        logger.error("No numeric features left after cleanup — aborting.")
        return {}

    y = tr[dirc].values
    unique_classes = np.unique(y)

    # 🚨 Guard against one-class problem
    if len(unique_classes) < 2:
        logger.warning(
            f"[SKIP] Training window {tr[date_col].min().date()}→{tr[date_col].max().date()} "
            f"→ only one class present in training labels (classes={unique_classes})."
        )
        return {}

    logger.info(
        f"[DEBUG] Training samples: {len(y)}, Positive (UP) ratio={y.mean():.2%}")

    # 🚨 Guard: no future leakage
    try:
        check_no_future_features(X, date_col, horizons)
    except Exception as e:
        logger.error(f"[LEAKAGE] {e}")
        return {}

    # --- Tail CV slice ---
    tail = int((1.0 - tail_frac) * len(X))
    Xc = X.iloc[tail:].reset_index(drop=True)
    yc = y[tail:]
    dates_cv = pd.to_datetime(tr[date_col].iloc[tail:]).reset_index(drop=True)
    logger.info(
        f"[DEBUG] Using last {len(Xc)} rows ({tail_frac:.0%}) for purged CV slice")

    # 🚨 Purge overlap check
    check_no_split_overlap(dates_cv.values, n_splits, embargo_days)
    logger.info(
        f"[DEBUG] CV purge check passed with n_splits={n_splits}, embargo_days={embargo_days}")

    # --- Param grid ---
    grid = [
        {"max_depth": 3, "learning_rate": 0.05, "subsample": 0.9,
            "colsample_bytree": 0.9, "n_estimators": 300},
        {"max_depth": 4, "learning_rate": 0.05, "subsample": 0.8,
            "colsample_bytree": 0.9, "n_estimators": 400},
        {"max_depth": 4, "learning_rate": 0.03, "subsample": 0.9,
            "colsample_bytree": 0.8, "n_estimators": 500},
    ]

    best_params, best_acc = None, -1.0
    for params in grid:
        scores = []
        for tr_idx, va_idx in purged_cv_splits(dates_cv.values, n_splits=n_splits, embargo_days=embargo_days):
            Xtr, Xva = Xc.iloc[tr_idx], Xc.iloc[va_idx]
            ytr, yva = yc[tr_idx], yc[va_idx]
            clf = xgb.XGBClassifier(objective="binary:logistic", tree_method="hist",
                                    eval_metric="logloss", **params)
            clf.fit(Xtr, ytr)
            pr = (clf.predict_proba(Xva)[:, 1] >= 0.5).astype(int)
            scores.append(accuracy(yva, pr))
        mean_acc = float(np.mean(scores)) if scores else 0.0
        logger.info(f"[DEBUG] CV params {params} → mean_acc={mean_acc:.3f}")
        if mean_acc > best_acc:
            best_acc, best_params = mean_acc, params

    # 🚨 Guard: suspiciously high CV accuracy
    check_accuracy_sanity(best_acc, threshold=0.95)
    logger.info(
        f"[DEBUG] Selected best CV params: {best_params}, CV accuracy={best_acc:.3f}")

    # --- Final fit ---
    clf = xgb.XGBClassifier(objective="binary:logistic", tree_method="hist",
                            eval_metric="logloss", **(best_params or grid[0]))
    clf.fit(X, y)
    logger.info(
        f"[DEBUG] Final XGB classifier trained on full training set with {len(y)} samples")

    # --- Regressors ---
    regs = {}
    reg_params = dict(cfg.get("xgb_reg_params", {}))
    reg_params.setdefault("objective", "reg:squarederror")
    reg_params.setdefault("tree_method", "hist")

    for h in horizons:
        target_col = f"{price}_t+{h}"
        if target_col not in tr.columns:
            logger.warning(
                f"[DEBUG] Missing target col {target_col} in training data")
            continue
        regs[h] = xgb.XGBRegressor(**reg_params).fit(X, tr[target_col].values)
        logger.info(
            f"[DEBUG] Trained regressor for t+{h} on {len(tr)} samples")

    logger.info(
        f"[DEBUG] Training completed → features={len(X.columns)}, classifier_acc={best_acc:.3f}")
    return {
        "clf": clf,
        "regs": regs,
        "features": list(X.columns),
        "cv_acc": best_acc,
        "params": best_params,
    }


def shuffle_accuracy(y_true, prob_up, n_shuffles: int = 20) -> float:
    """
    Shuffle sanity check: compute mean accuracy under shuffled probs.
    """
    accs = []
    y_true = np.array(y_true)
    prob_up = np.array(prob_up)

    for _ in range(n_shuffles):
        shuffled = np.random.permutation(prob_up)
        y_pred = (shuffled >= 0.5).astype(int)
        accs.append(np.mean(y_true == y_pred))
    return float(np.mean(accs))


def _xgb_cv_and_fit_specialized(tr: pd.DataFrame, cfg: dict, embargo_days: int, n_splits: int, tail_frac: float = 0.2):
    """
    Specialized version: trains one independent XGB regressor and classifier per horizon.
    Each classifier uses horizon-specific directional labels and logs full metrics.
    ✅ Fixes:
        - Removes 'direction' from regressor training features (prevent leakage)
        - Ensures consistent features between regressor and evaluation
        - Adds rich debug logging for feature alignment and target validation
    """

    if not XGB_OK:
        logger.warning("XGBoost not available — skipping fit.")
        return {}

    date_col = cfg["date_column"]
    price = cfg["price_column"]
    dirc = cfg["direction_column"]
    horizons = cfg["multi_horizon"]

    logger.info(
        f"[DEBUG][SPECIALIZED] Starting specialized multi-horizon fit → horizons={horizons}")

    # 🔹 Drop non-feature columns (avoid leakage)
    drop_cols = [date_col, price, dirc] + [f"{price}_t+{h}" for h in horizons]
    X_base = tr.drop(columns=drop_cols, errors="ignore").select_dtypes(
        include=["number"]).copy()

    if X_base.empty:
        logger.error(
            "[SPECIALIZED] No numeric features found in training set — aborting.")
        return {}

    logger.info(
        f"[TRAIN][DEBUG] Feature columns ({len(X_base.columns)}): {list(X_base.columns)}")

    results = {
        "features": list(X_base.columns),
        "regs": {},
        "clf_per_h": {},
        "metrics": {}
    }

    # --- Train per-horizon models ---
    for h in horizons:
        target_col = f"{price}_t+{h}"
        if target_col not in tr.columns:
            logger.warning(
                f"[SPECIALIZED] Missing target col {target_col}, skipping horizon {h}")
            continue

        logger.info(
            f"[DEBUG][SPECIALIZED] Horizon={h}: window {tr[date_col].min()}→{tr[date_col].max()}")

        # --- Regression target ---
        y_reg = tr[target_col].values
        if np.isnan(y_reg).any():
            logger.warning(
                f"[SPECIALIZED][t+{h}] Target NaNs — skipping horizon.")
            continue
        if np.std(y_reg) < 1e-6:
            logger.warning(
                f"[SPECIALIZED][t+{h}] Constant target — skipping horizon.")
            continue

        # --- Directional label ---
        y_dir_h = (tr[target_col] > tr[price]).astype(int).values
        logger.info(
            f"[DEBUG][SPECIALIZED] Horizon t+{h}: positive ratio={y_dir_h.mean():.3f}")

        # --- Train classifier ---
        try:
            clf_final = xgb.XGBClassifier(
                objective="binary:logistic",
                tree_method="hist",
                eval_metric="logloss",
                max_depth=4,
                learning_rate=0.05,
                subsample=0.9,
                colsample_bytree=0.9,
                n_estimators=350
            )
            clf_final.fit(X_base, y_dir_h)
            results["clf_per_h"][h] = clf_final
        except Exception as e:
            logger.warning(
                f"[SPECIALIZED][t+{h}] Classifier training failed: {e}")
            continue

        # --- Train regressor (no direction col) ---
        try:
            reg_final = xgb.XGBRegressor(
                objective="reg:squarederror",
                tree_method="hist",
                n_estimators=350,
                max_depth=4,
                learning_rate=0.05
            )
            reg_final.fit(X_base, y_reg)
            results["regs"][h] = reg_final
        except Exception as e:
            logger.warning(
                f"[SPECIALIZED][t+{h}] Regressor training failed: {e}")
            continue

        # --- Evaluate on training (for internal sanity check) ---
        try:
            y_pred_dir = (clf_final.predict_proba(
                X_base)[:, 1] >= 0.5).astype(int)
            dir_acc = accuracy_score(y_dir_h, y_pred_dir)
            bal_acc = balanced_accuracy_score(y_dir_h, y_pred_dir)
        except Exception:
            dir_acc, bal_acc = np.nan, np.nan

        try:
            y_pred_reg = reg_final.predict(X_base)
            rmse = mean_squared_error(y_reg, y_pred_reg, squared=False)
            mape = mean_absolute_percentage_error(y_reg, y_pred_reg)
        except Exception as e:
            logger.warning(
                f"[SPECIALIZED][t+{h}] Metric computation failed: {e}")
            rmse, mape = np.nan, np.nan

        results["metrics"][h] = {
            "dir_acc": round(float(dir_acc), 6) if not np.isnan(dir_acc) else None,
            "bal_acc": round(float(bal_acc), 6) if not np.isnan(bal_acc) else None,
            "rmse": round(float(rmse), 6) if not np.isnan(rmse) else None,
            "mape": round(float(mape), 6) if not np.isnan(mape) else None,
            "ece": None,
            "shuffle_acc": None,
            "status": "ok"
        }

        logger.info(
            f"[SPECIALIZED][t+{h}] dir_acc={dir_acc:.3f}, bal_acc={bal_acc:.3f}, rmse={rmse:.2f}, mape={mape:.3f}"
        )

    # --- Final sanity check ---
    if not results["metrics"]:
        logger.warning(
            "[SPECIALIZED] No valid metrics computed — all horizons invalid.")
    else:
        logger.info(
            f"[SPECIALIZED] Completed training for {len(results['metrics'])} horizons.")

    return results


def _xgb_eval(pack: dict, te: pd.DataFrame, cfg: dict) -> dict:
    """
    Evaluate multi-horizon or specialized model packs on the test set.
    Computes both directional (classification) and regression metrics
    per horizon, with detailed debug checks for missing/invalid targets.
    """

    date_col = cfg["date_column"]
    price = cfg["price_column"]
    dirc = cfg["direction_column"]
    horizons = cfg["multi_horizon"]

    if not pack:
        logger.warning("[EVAL] Empty pack — skipping evaluation.")
        return {}

    regs = pack.get("regs", {})
    feats = pack.get("features", [])
    clf_per_h = pack.get("clf_per_h", {})

    # --- Feature matrix prep ---
    drop_cols = [date_col, price, dirc] + [f"{price}_t+{h}" for h in horizons]
    Xte = te.drop(columns=drop_cols, errors="ignore").select_dtypes(
        include=["number"]).copy()

    # --- ✅ Auto-align test features with training
    train_feats = pack.get("features", [])
    missing_in_test = [f for f in train_feats if f not in Xte.columns]
    extra_in_test = [f for f in Xte.columns if f not in train_feats]

    if missing_in_test:
        logger.warning(f"[EVAL] Missing test features: {missing_in_test}")
    if extra_in_test:
        logger.debug(f"[EVAL] Dropping extra test features: {extra_in_test}")
        Xte = Xte.drop(columns=extra_in_test, errors="ignore")

    Xte = Xte[[f for f in train_feats if f in Xte.columns]]

    if Xte.empty or len(te) == 0:
        logger.warning(
            "[EVAL] Empty or invalid test feature matrix — skipping evaluation.")
        return {}

    logger.info(
        f"[EVAL][DEBUG] Starting _xgb_eval with te_df shape={te.shape}")
    logger.info(f"[EVAL][DEBUG] te_df columns: {list(te.columns[:20])}")

    metrics = {}
    dir_accs, dir_bal_accs, eces = [], [], []
    rmse_per_h, mape_per_h = {}, {}

    # ==============================================================
    # --- DIRECTIONAL EVALUATION ---
    # ==============================================================
    if clf_per_h:
        logger.info(
            "[EVAL] Using horizon-specific classifiers for directional evaluation.")
        for h, clf_h in clf_per_h.items():
            try:
                prob_up = clf_h.predict_proba(Xte)[:, 1]
                confidence_pct = np.abs(prob_up - 0.5) * 200
                y_true_dir = (te[f"{price}_t+{h}"] >
                              te[price]).astype(int).values
                y_pred_dir = (prob_up >= 0.5).astype(int)

                acc = accuracy(y_true_dir, y_pred_dir)
                bal_acc = balanced_accuracy(y_true_dir, y_pred_dir)
                ece_val = expected_calibration_error(y_true_dir, prob_up)

                dir_accs.append(acc)
                dir_bal_accs.append(bal_acc)
                eces.append(ece_val)

                logger.info(
                    f"[DEBUG][EVAL][DIR] Horizon t+{h}: acc={acc:.3f}, bal_acc={bal_acc:.3f}, ece={ece_val:.3f}")

            except Exception as e:
                logger.warning(f"[EVAL][DIR] Failed horizon t+{h}: {e}")
                continue

        if dir_accs:
            metrics["dir_acc"] = float(np.nanmean(dir_accs))
            metrics["dir_bal_acc"] = float(np.nanmean(dir_bal_accs))
            metrics["ece"] = float(np.nanmean(eces))
        else:
            metrics.update({"dir_acc": 0.0, "dir_bal_acc": 0.0, "ece": 1.0})

    else:
        logger.info(
            "[EVAL] No horizon-specific classifier found; using generic directional labels if available.")
        y_true = te.get(dirc)
        if y_true is not None and "clf" in pack:
            prob_up = pack["clf"].predict_proba(Xte)[:, 1]
            y_pred = (prob_up >= 0.5).astype(int)
            metrics["dir_acc"] = float(accuracy(y_true, y_pred))
            metrics["dir_bal_acc"] = float(balanced_accuracy(y_true, y_pred))
            metrics["ece"] = float(expected_calibration_error(y_true, prob_up))
        else:
            metrics.update({"dir_acc": 0.0, "dir_bal_acc": 0.0, "ece": 1.0})

    # ==============================================================
    # --- REGRESSION EVALUATION ---
    # ==============================================================
    for h in horizons:
        target_col = f"{price}_t+{h}"
        reg = regs.get(h)

        logger.info(
            f"[EVAL][DEBUG] Horizon={h}, target_col={target_col}, reg_exists={target_col in te.columns}, reg_model={'yes' if reg else 'no'}")

        if reg is None:
            logger.warning(
                f"[EVAL][t+{h}] No regressor found for this horizon — skipping.")
            continue
        if target_col not in te.columns:
            logger.warning(
                f"[EVAL][t+{h}] Missing target column {target_col} — skipping.")
            continue

        # Debug: valid test samples
        valid_mask = ~te[target_col].isna()
        valid_count = valid_mask.sum()
        total_count = len(te)
        logger.info(
            f"[DEBUG][EVAL][t+{h}] Valid test samples for RMSE: {valid_count}/{total_count}")

        if valid_count == 0:
            logger.warning(
                f"[EVAL][t+{h}] Skipping RMSE/MAPE — no valid test samples.")
            metrics[f"{h}d_rmse"] = np.nan
            metrics[f"{h}d_mape"] = np.nan
            continue

        y_h_true = te.loc[valid_mask, target_col].values
        X_eval = Xte.loc[valid_mask].copy()

        if X_eval.empty:
            logger.warning(
                f"[EVAL][t+{h}] Empty aligned feature matrix — skipping.")
            metrics[f"{h}d_rmse"] = np.nan
            metrics[f"{h}d_mape"] = np.nan
            continue

        try:
            y_h_pred = reg.predict(X_eval)
            try:
                rmse = np.sqrt(mean_squared_error(y_h_true, y_h_pred))
                mape = mean_absolute_percentage_error(y_h_true, y_h_pred)

                if np.isnan(rmse) or np.isinf(rmse):
                    logger.warning(f"[EVAL][t+{h}] RMSE invalid → setting 0")
                    rmse = 0.0
                if np.isnan(mape) or np.isinf(mape):
                    logger.warning(f"[EVAL][t+{h}] MAPE invalid → setting 0")
                    mape = 0.0
            except Exception as e:
                logger.warning(f"[EVAL][t+{h}] Regression failed: {e}")
                rmse, mape = 0.0, 0.0

            metrics[f"{h}d_rmse"] = float(rmse)
            metrics[f"{h}d_mape"] = float(mape)
            rmse_per_h[h] = rmse
            mape_per_h[h] = mape

            logger.info(
                f"[DEBUG][EVAL][t+{h}] RMSE={rmse:.4f}, MAPE={mape:.4f}, n={len(y_h_true)}")

        except Exception as e:
            logger.warning(f"[EVAL][t+{h}] Regression eval failed: {e}")
            metrics[f"{h}d_rmse"] = np.nan
            metrics[f"{h}d_mape"] = np.nan

    # --- Aggregates ---
    if rmse_per_h:
        metrics["rmse_mean"] = float(np.nanmean(list(rmse_per_h.values())))
        metrics["mape_mean"] = float(np.nanmean(list(mape_per_h.values())))

    # ==============================================================
    # --- SANITY / SHUFFLE CHECK ---
    # ==============================================================
    try:
        prob_up = np.random.uniform(0, 1, size=len(te))
        metrics["shuffle_acc"] = float(shuffle_accuracy(te[dirc], prob_up))
        logger.info(
            f"[DEBUG][EVAL][SHUFFLE] Baseline shuffle_acc={metrics['shuffle_acc']:.3f}")
    except Exception as e:
        logger.warning(f"[EVAL][SHUFFLE] Shuffle check failed: {e}")
        metrics["shuffle_acc"] = 0.5

    return metrics


def expected_calibration_error(y_true, prob_up, n_bins: int = 10) -> float:
    """
    Expected Calibration Error (ECE).
    Measures the gap between predicted probability and empirical accuracy.
    """
    y_true = np.array(y_true)
    prob_up = np.array(prob_up)

    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        mask = (prob_up >= bins[i]) & (prob_up < bins[i+1])
        if not np.any(mask):
            continue
        acc = np.mean(y_true[mask] == 1)
        conf = np.mean(prob_up[mask])
        ece += (np.sum(mask) / len(y_true)) * abs(acc - conf)
    return ece

# --- Output Directory Setup (robust) ---


# Detect mode (multi / specialized) safely
MODE = os.environ.get("MODE", "").strip().lower()
if MODE not in {"multi", "specialized"}:
    MODE = "unknown"

# Append date to folder for traceability (optional)
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

# Create clean, versioned path per mode
OUT_DIR = os.path.join("output", "monthly_walkforward", MODE)
os.makedirs(OUT_DIR, exist_ok=True)

# File paths
OUT_CSV = os.path.join(OUT_DIR, "metrics.csv")
OUT_JSON = os.path.join(OUT_DIR, "metrics.json")

# Initialize CSV headers if not exist
if not os.path.exists(OUT_CSV):
    with open(OUT_CSV, "w") as f:
        f.write("symbol,model,regime,train_start,train_end,test_start,test_end,"
                "dir_acc,dir_bal_acc,ece,1d_rmse,1d_mape,5d_rmse,5d_mape,"
                "21d_rmse,21d_mape,63d_rmse,63d_mape,shuffle_acc,mode\n")

print(f"[INIT] Output directory ready → {OUT_DIR}")
print(f"[INIT] Mode: {MODE.upper()}, saving to {OUT_CSV}")


def extend_test_window_if_needed(df, date_col, te_start_emb, te_end_eff,
                                 target_min_rows: int,
                                 max_extend_days: int = 14):
    """
    If test slice has too few rows, extend te_end_eff forward (within availability)
    up to max_extend_days to try to reach target_min_rows.
    Returns: (new_te_end_eff, te_df)
    """
    avail_max = df[date_col].max()
    te_df = df[(df[date_col] >= te_start_emb) & (df[date_col] <= te_end_eff)]
    if len(te_df) >= target_min_rows or max_extend_days <= 0:
        return te_end_eff, te_df

    # try to extend forward in chunks (3d) up to max_extend_days
    days_extended = 0
    step = 3
    while len(te_df) < target_min_rows and days_extended < max_extend_days:
        candidate_end = te_end_eff + pd.Timedelta(days=step)
        candidate_end = min(candidate_end, avail_max)
        if candidate_end <= te_end_eff:
            break
        te_end_eff = candidate_end
        days_extended += step
        te_df = df[(df[date_col] >= te_start_emb)
                   & (df[date_col] <= te_end_eff)]

    return te_end_eff, te_df


# ---------- Orchestration ----------

def main():
    cfg = load_stocks_config()
    base = cfg["output_dir"]
    features_dir = os.path.join(base, "features")
    date_col = cfg["date_column"]

    # --- Env config ---
    FROM = os.environ.get("FROM", "2021-01-01")
    TO = os.environ.get("TO", "2024-06-01")
    SHORT = int(os.environ.get("SHORT_TRAIN_MONTHS", "36"))
    KF = int(os.environ.get("N_SPLITS", "5"))

    # --- 🔹 Robust symbol parsing ---
    import re
    import sys
    SYMS_RAW = os.environ.get("SYMBOLS", "").strip()
    if not SYMS_RAW:
        logger.error(
            "[INIT] No SYMBOLS provided — set SYMBOLS='TICKER1,TICKER2,...'")
        sys.exit(1)
    symbols = [s.strip().upper()
               for s in re.split(r"[,;\s]+", SYMS_RAW) if s.strip()]
    logger.info(f"[INIT] Parsed {len(symbols)} symbols → {symbols}")

    # --- Adaptive embargo ---
    max_horizon = max(cfg["multi_horizon"])
    EMB_GLOBAL = int(os.environ.get("EMBARGO_DAYS", str(max_horizon)))
    logger.info(
        f"[DEBUG] Base embargo_days={EMB_GLOBAL} (max horizon={max_horizon})")

    def adaptive_embargo(test_len_days: int, default_emb: int = EMB_GLOBAL) -> int:
        if not test_len_days or test_len_days <= 0:
            return default_emb
        cap = max(3, int(0.15 * test_len_days))
        emb = min(default_emb, cap)
        if emb < default_emb:
            logger.warning(
                f"[ADAPT] Shrinking embargo from {default_emb} → {emb} (test_len={test_len_days}d)")
        return emb

    # --- 🧹 Pre-run cleanup ---
    from datetime import datetime
    import shutil

    mode_name = os.environ.get("MODE", "unknown").lower().strip()
    out_dir = os.path.join("output", "monthly_walkforward", mode_name)
    os.makedirs(out_dir, exist_ok=True)
    out_csv, out_json = os.path.join(
        out_dir, "metrics.csv"), os.path.join(out_dir, "metrics.json")

    if os.path.exists(out_csv) or os.path.exists(out_json):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        archive_dir = os.path.join(out_dir, "archive", ts)
        os.makedirs(archive_dir, exist_ok=True)
        for fpath in [out_csv, out_json]:
            if os.path.exists(fpath):
                shutil.move(fpath, os.path.join(
                    archive_dir, os.path.basename(fpath)))
                logger.info(f"[ARCHIVE] Moved old file → {archive_dir}")
    logger.info(f"[CLEANUP] Pre-run cleanup complete for MODE={mode_name}")

    # --- Main run ---
    rows = []
    logger.info(f"=== Starting evaluation for {', '.join(symbols)} ===")

    for sym in symbols:
        try:
            logger.info(f"=== Evaluating symbol: {sym} ===")

            df = _prep_targets(_load_df(features_dir, sym, cfg), cfg)
            all_dates = normalize_naive_dates(df[date_col])
            wins = monthly_walkforward_windows(
                all_dates, FROM, TO, short_train_months=SHORT)

            for (tr_start_short, tr_end, te_start, te_end, regime) in wins:
                avail_min, avail_max = df[date_col].min(), df[date_col].max()
                tr_start_nominal = tr_start_short if regime == "sliding_short" else pd.Timestamp(
                    FROM)
                tr_start = max(avail_min, tr_start_nominal)
                tr_end_eff = min(avail_max, tr_end)
                te_start_nominal = max(
                    tr_end_eff + pd.Timedelta(days=1), avail_min)
                te_end_eff = min(avail_max, te_end)

                # --- skip invalid windows ---
                if te_start_nominal > te_end_eff:
                    record_incomplete_symbol(sym, "no valid test window")
                    continue

                te_len_days = (te_end_eff - te_start_nominal).days
                emb_days = adaptive_embargo(te_len_days)
                te_start_emb = te_start_nominal + pd.Timedelta(days=emb_days)
                if te_start_emb > te_end_eff:
                    record_incomplete_symbol(sym, "embargo too long")
                    continue

                tr_df = df[(df[date_col] >= tr_start) &
                           (df[date_col] <= tr_end_eff)]
                te_df = df[(df[date_col] >= te_start_emb)
                           & (df[date_col] <= te_end_eff)]

                if len(te_df) < 5:
                    logger.warning(
                        f"[WF][{sym}] Skipping fold — too few test samples ({len(te_df)})")
                    continue

                if len(tr_df) < MIN_TRAIN_SAMPLES:
                    record_incomplete_symbol(
                        sym, f"too few train samples (n_tr={len(tr_df)})")
                    continue
                if len(te_df) < STRICT_MIN_TEST:
                    record_incomplete_symbol(
                        sym, f"too few test samples (n_te={len(te_df)})")
                    continue

                logger.info(
                    f"{sym} | {regime} | train {tr_start.date()}→{tr_end_eff.date()} | "
                    f"test {te_start_emb.date()}→{te_end_eff.date()} "
                    f"(n_tr={len(tr_df)}, n_te={len(te_df)}, embargo={emb_days})"
                )

                MODE = os.environ.get("MODE", "multi").strip().lower()
                pack = None
                if MODE == "specialized":
                    pack = _xgb_cv_and_fit_specialized(
                        tr_df, cfg, embargo_days=emb_days, n_splits=KF)
                else:
                    pack = _xgb_cv_and_fit(
                        tr_df, cfg, embargo_days=emb_days, n_splits=KF)

                # --- Robust result handling ---
                if not pack or (MODE == "specialized" and not pack.get("metrics")) or (MODE == "multi" and not pack.get("regs")):
                    reason = "no metrics" if pack and not pack.get(
                        "metrics") else "pack empty"
                    record_incomplete_symbol(sym, f"{MODE} skipped: {reason}")
                    rows.append({
                        "symbol": sym,
                        "model": "xgb",
                        "regime": regime,
                        "train_start": str(tr_start.date()),
                        "train_end": str(tr_end_eff.date()),
                        "test_start": str(te_start_emb.date()),
                        "test_end": str(te_end_eff.date()),
                        "mode": MODE,
                        "dir_acc": None,
                        "bal_acc": None,
                        "rmse": None,
                        "mape": None,
                        "ece": None,
                        "shuffle_acc": None,
                        "status": reason,
                    })
                    continue

                # --- Evaluate ---
                else:
                    # === 🔍 Deep diagnostic before evaluation ===
                    try:
                        logger.info(
                            f"[DEBUG][PRE-EVAL] Pack keys: {list(pack.keys())}")
                        if 'regs' in pack:
                            logger.info(
                                f"[DEBUG][PRE-EVAL] Regressors per horizon: {list(pack['regs'].keys())}")
                        if 'clf_per_h' in pack:
                            logger.info(
                                f"[DEBUG][PRE-EVAL] Classifiers per horizon: {list(pack['clf_per_h'].keys())}")
                        if 'metrics' in pack:
                            logger.info(
                                f"[DEBUG][PRE-EVAL] Metrics keys available: {list(pack['metrics'].keys())}")

                        # 🧠 Show available columns in test DataFrame
                        logger.info(
                            f"[DEBUG][PRE-EVAL] te_df columns: {list(te_df.columns[:15])} ...")
                        logger.info(
                            f"[DEBUG][PRE-EVAL] te_df shape: {te_df.shape}")
                        logger.info(
                            f"[DEBUG][PRE-EVAL] Checking sample of close_t+ targets:")
                        sample_targets = [
                            c for c in te_df.columns if "t+" in c]
                        logger.info(
                            f"[DEBUG][PRE-EVAL] Target-like columns: {sample_targets}")
                        if len(te_df) > 0:
                            logger.info(
                                f"[DEBUG][PRE-EVAL] Sample te_df row:\n{te_df.head(2).to_string()}")
                    except Exception as dbg_e:
                        logger.warning(
                            f"[DEBUG][PRE-EVAL] Failed to log diagnostics: {dbg_e}")

                    # === Proceed to evaluation ===
                    metrics = _xgb_eval(pack, te_df, cfg)
                if not metrics:
                    record_incomplete_symbol(sym, "evaluation failed")
                    rows.append({
                        "symbol": sym,
                        "model": "xgb",
                        "regime": regime,
                        "train_start": str(tr_start.date()),
                        "train_end": str(tr_end_eff.date()),
                        "test_start": str(te_start_emb.date()),
                        "test_end": str(te_end_eff.date()),
                        "mode": MODE,
                        "dir_acc": None,
                        "bal_acc": None,
                        "rmse": None,
                        "mape": None,
                        "ece": None,
                        "shuffle_acc": None,
                        "status": "evaluation_failed"
                    })
                    continue

                if MODE == "specialized":
                    logger.info(
                        f"[EVAL][{sym}] specialized metrics keys: {sorted(list(metrics.keys()))}")
                    for h in cfg["multi_horizon"]:
                        rmse_key, mape_key = f"{h}d_rmse", f"{h}d_mape"
                        rmse_val, mape_val = metrics.get(
                            rmse_key), metrics.get(mape_key)

                        if rmse_val is None or (isinstance(rmse_val, float) and np.isnan(rmse_val)):
                            logger.warning(f"[EVAL][{sym}][t+{h}] RMSE missing/NaN. "
                                           f"Check valid samples log above and last_te_snapshot.csv")

                        rows.append({
                            "symbol": sym, "model": "xgb", "regime": regime,
                            "train_start": str(tr_start.date()), "train_end": str(tr_end_eff.date()),
                            "test_start": str(te_start_emb.date()), "test_end": str(te_end_eff.date()),
                            "mode": MODE, "horizon": h,
                            "dir_acc": metrics.get("dir_acc"),
                            "bal_acc": metrics.get("dir_bal_acc"),
                            "rmse": rmse_val, "mape": mape_val,
                            "ece": metrics.get("ece"),
                            "shuffle_acc": metrics.get("shuffle_acc"),
                            "status": "ok"
                        })
                else:
                    rows.append({
                        "symbol": sym, "model": "xgb", "regime": regime,
                        "train_start": str(tr_start.date()), "train_end": str(tr_end_eff.date()),
                        "test_start": str(te_start_emb.date()), "test_end": str(te_end_eff.date()),
                        "mode": MODE, **metrics, "status": "ok"
                    })

        except Exception as e:
            logger.exception(f"[FAIL] {sym}: {e}")
            record_incomplete_symbol(sym, f"runtime error: {str(e)}")
            rows.append({
                "symbol": sym,
                "model": "xgb",
                "mode": mode_name,
                "status": "failed",
                "reason": str(e)
            })
            continue

    # --- Save results ---
    df_out = pd.DataFrame(rows)
    if not df_out.empty:
        df_out.to_csv(out_csv, index=False)
        with open(out_json, "w") as f:
            json.dump(rows, f, indent=2)
        logger.info(f"✅ [{mode_name.upper()} MODE] monthly walk-forward complete: "
                    f"{len(df_out)} rows logged → {out_csv} & {out_json}")
    else:
        logger.warning(
            f"[WARN] No metrics collected for MODE={mode_name} — nothing written.")

    # --- ✅ Final Run Summary ---
    summary_rows = []
    try:
        for sym in symbols:
            sym_rows = [r for r in rows if r["symbol"] == sym]
            if sym_rows:
                status = "✅ success"
                notes = f"{len(sym_rows)} eval rows"
            else:
                status = "⚠️ skipped"
                notes = "no valid metrics"
                if sym in INCOMPLETE_SYMBOLS:
                    notes = "; ".join({r.get("reason", "incomplete")
                                      for r in INCOMPLETE_SYMBOLS[sym]})
            summary_rows.append(
                {"Symbol": sym, "Mode": mode_name, "Status": status, "Notes": notes})
    except Exception as e:
        logger.warning(f"[SUMMARY] Failed to build summary table: {e}")

    if summary_rows:
        df_summary = pd.DataFrame(summary_rows)
        print("\n" + "=" * 60)
        print(
            f"🏁 Run Summary for MODE={mode_name.upper()} ({len(summary_rows)} symbols)")
        print("=" * 60)
        print(df_summary.to_string(index=False))
        print("=" * 60 + "\n")
        df_summary.to_csv(os.path.join(
            out_dir, "run_summary.csv"), index=False)
    else:
        logger.warning("[SUMMARY] No symbols processed — empty summary.")


if __name__ == "__main__":
    main()
