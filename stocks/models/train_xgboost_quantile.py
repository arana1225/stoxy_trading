"""
XGBoost Quantile Regression Trainer
------------------------------------

Trains one XGBRegressor per (symbol, horizon, quantile) using the
`reg:quantileerror` objective.

Quantiles: [0.10, 0.25, 0.50, 0.75, 0.90]
Target   : log-return over the horizon  =>  ln(close_t+h / close_t)
Artifact : xgb_quantile_q{int(q*100)}_t+{h}_{symbol}_v{version}.joblib

The log-return target has two advantages:
  1. Symmetric around 0 — quantile symmetry assumption holds better.
  2. Band containment is directly interpretable as % move probability.

Calibration metric (stored in artifact):
  For the (q=0.25, q=0.75) band, what fraction of held-out log-returns
  fall inside?  Target ≈ 0.50.  For (q=0.10, q=0.90): target ≈ 0.80.

Same ML safety contracts as train_xgboost_model.py:
  - 70/15/15 time-based split via three_way_time_split()
  - Feature selection driven by q=0.50 model importances
  - Leakage guard: check_no_future_features + strip_target_like_columns
  - No walk-forward gate for quantile models (governance is on the
    direction classifier; quantile model is informational/calibration).
"""

import os
import json
import datetime as dt
import joblib
import numpy as np
import pandas as pd
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from xgboost import XGBRegressor

from core.config import load_stocks_config, get_training_symbols
from core.logging_utils import setup_logging
from services.learning.leakage_guard import (
    check_no_future_features,
    strip_target_like_columns,
)
from stocks.models.hyperparameter_tuning import (
    three_way_time_split,
    FeatureSelector,
    HyperparameterTuner,
    _build_purged_time_series_cv,
    _training_cfg,
)

logger = setup_logging("stocks.train_xgb_quantile")

QUANTILES: List[float] = [0.10, 0.25, 0.50, 0.75, 0.90]

# Calibration: expected coverage for each band defined by (lo_q, hi_q)
_CALIBRATION_BANDS: List[Tuple[float, float, float]] = [
    (0.10, 0.90, 0.80),  # 80 % of returns should fall inside
    (0.25, 0.75, 0.50),  # 50 % of returns should fall inside
]


def _q_tag(q: float) -> str:
    """'0.1' → 'q10', '0.75' → 'q75'."""
    return f"q{int(round(q * 100))}"


def _resolve_feature_path(features_dir: str, symbol: str) -> str:
    candidates = [
        os.path.join(features_dir, f"{symbol}_with_sentiment.parquet"),
        os.path.join(features_dir, f"{symbol}_features.parquet"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    raise FileNotFoundError(f"No features found for {symbol} in {features_dir}")


def _make_log_return_target(df: pd.DataFrame, price_col: str, h: int) -> pd.Series:
    future_price = df[price_col].shift(-h)
    current_price = df[price_col].replace(0, np.nan)
    ratio = future_price / current_price
    # Guard: clip extreme ratios (>10x or <0.1x) to avoid numerical blow-up
    ratio = ratio.clip(lower=0.1, upper=10.0)
    return np.log(ratio)


def _band_coverage(
    y_true: np.ndarray,
    y_lo: np.ndarray,
    y_hi: np.ndarray,
) -> float:
    """Fraction of true values inside [lo, hi] band."""
    inside = ((y_true >= y_lo) & (y_true <= y_hi)).sum()
    return float(inside / max(len(y_true), 1))


def _build_quantile_regressor(
    q: float,
    params: Dict[str, Any],
    *,
    n_estimators: int = 400,
    early_stop: bool = True,
    early_stopping_rounds: int = 50,
    n_jobs: int = 1,
) -> XGBRegressor:
    p = {**params}
    p.setdefault("n_estimators", n_estimators)
    kwargs: Dict[str, Any] = dict(
        objective="reg:quantileerror",
        quantile_alpha=float(q),
        eval_metric="quantile",
        random_state=42,
        n_jobs=n_jobs,
    )
    if early_stop:
        kwargs["early_stopping_rounds"] = early_stopping_rounds
    return XGBRegressor(**kwargs, **p)


def _tune_quantile_regressor(
    q: float,
    X_train: pd.DataFrame,
    y_train: np.ndarray,
    train_dates: pd.Series,
    *,
    horizon: int,
    tcfg: Dict[str, Any],
) -> Tuple[Dict[str, Any], XGBRegressor]:
    """
    Run GridSearchCV on q=0.50 (median) only — the median has the smoothest
    loss surface and is the most stable target for a purged-CV grid search.
    Other quantiles reuse the same best_params; this avoids running 5× grid
    searches (expensive) while still getting a well-regularised model.

    Returns (best_params, tuning_model_on_train).
    """
    # Use the existing HyperparameterTuner regressor grid (horizon-adaptive)
    tuner = HyperparameterTuner(horizon=horizon, model_type="regressor")
    param_grid = tuner.get_param_grid()

    from sklearn.model_selection import GridSearchCV

    base_reg = _build_quantile_regressor(
        q=0.5,
        params={},
        n_estimators=int(tcfg.get("n_estimators_cap", 200)),
        early_stop=False,
        n_jobs=int(tcfg.get("xgb_n_jobs", 1)),
    )

    cv_splits = _build_purged_time_series_cv(
        train_dates,
        embargo_days=max(int(horizon), 1),
        max_splits=5,
    )

    gs = GridSearchCV(
        estimator=base_reg,
        param_grid=param_grid,
        cv=cv_splits,
        scoring="neg_mean_pinball_loss",
        n_jobs=int(tcfg.get("grid_search_n_jobs", 1)),
        verbose=0,
        error_score=np.nan,
    )
    gs.fit(X_train, y_train)

    best_params = gs.best_params_
    logger.info("[Q-TUNE] horizon t+%s | best CV neg_pinball=%.5f | params=%s",
                horizon, gs.best_score_, best_params)

    # Tuning model (for feature selection only)
    tm = _build_quantile_regressor(
        q=0.5,
        params=best_params,
        n_estimators=int(tcfg.get("n_estimators_cap", 200)),
        early_stop=False,
        n_jobs=int(tcfg.get("xgb_n_jobs", 1)),
    )
    tm.fit(X_train, y_train)
    return best_params, tm


def _fit_quantile_model(
    q: float,
    best_params: Dict[str, Any],
    X_train: pd.DataFrame,
    y_train: np.ndarray,
    X_val: pd.DataFrame,
    y_val: np.ndarray,
    *,
    tcfg: Dict[str, Any],
) -> Tuple[XGBRegressor, int]:
    """Fit a final quantile model with early stopping on validation."""
    n_est_cap = int(tcfg.get("n_estimators_post_grid_cap", 400))
    early_rounds = int(tcfg.get("early_stopping_rounds", 50))
    n_jobs = int(tcfg.get("xgb_n_jobs", 1))

    model = _build_quantile_regressor(
        q=q,
        params=best_params,
        n_estimators=n_est_cap,
        early_stop=True,
        early_stopping_rounds=early_rounds,
        n_jobs=n_jobs,
    )
    model.fit(
        X_train, y_train,
        eval_set=[(X_val, y_val)],
        verbose=False,
    )
    best_iter = int(getattr(model, "best_iteration", -1) or -1)
    return model, best_iter


def train_quantile_models(
    *,
    symbol: str,
    cfg: Optional[Dict[str, Any]] = None,
    dataset_version: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Train quantile regression models for all (horizon, quantile) combos.

    Returns a summary dict keyed by horizon with per-quantile artifact paths
    and calibration metrics.
    """
    if cfg is None:
        cfg = load_stocks_config()

    tcfg = _training_cfg(cfg)
    features_dir = os.path.join(cfg["output_dir"], "features")
    models_dir = os.path.join(cfg["output_dir"], "models")
    os.makedirs(models_dir, exist_ok=True)

    features_path = _resolve_feature_path(features_dir, symbol)
    df = pd.read_parquet(features_path)

    price_col = cfg["price_column"]
    date_col = cfg["date_column"]
    horizons: List[int] = cfg["multi_horizon"]

    df = strip_target_like_columns(
        df, horizons,
        extra_columns=[cfg.get("direction_column", "direction")],
    )
    df = df.sort_values(date_col).reset_index(drop=True)

    X_base = df.drop(
        columns=[price_col, date_col,
                 cfg.get("ticker_column", "Ticker"), "ticker"],
        errors="ignore",
    ).select_dtypes(include=["number"])
    X_base = strip_target_like_columns(X_base, horizons,
                                        extra_columns=[cfg.get("direction_column", "direction")])
    check_no_future_features(X_base.columns, horizons)

    summary: Dict[str, Any] = {"symbol": symbol, "horizons": {}}

    for h in horizons:
        logger.info("[Q-TRAIN] %s → t+%s", symbol, h)

        # Build log-return target
        log_ret = _make_log_return_target(df, price_col, h)
        df[f"log_ret_t+{h}"] = log_ret

        valid_mask = df[f"log_ret_t+{h}"].notna() & np.isfinite(df[f"log_ret_t+{h}"])
        df_valid = df.loc[valid_mask].copy()

        if len(df_valid) < 100:
            logger.warning("[Q-TRAIN] Not enough rows for %s t+%s: %s — skipping",
                           symbol, h, len(df_valid))
            summary["horizons"][h] = {"status": "skipped", "reason": "insufficient_rows"}
            continue

        try:
            target_col = f"log_ret_t+{h}"
            train_df, val_df, test_df = three_way_time_split(
                df_valid, date_col=date_col, embargo_days=max(int(h), 1)
            )

            X_train_full = X_base.loc[train_df.index]
            X_val_full = X_base.loc[val_df.index]
            X_test_full = X_base.loc[test_df.index]
            y_train = train_df[target_col].values
            y_val = val_df[target_col].values
            y_test = test_df[target_col].values

            # Tune once on q=0.50 (median), reuse params for all quantiles
            best_params, tuning_model = _tune_quantile_regressor(
                q=0.5,
                X_train=X_train_full,
                y_train=y_train,
                train_dates=train_df[date_col],
                horizon=h,
                tcfg=tcfg,
            )

            # Feature selection driven by median model
            selector = FeatureSelector(importance_threshold=0.001)
            selected_features = selector.select_from_model(
                tuning_model,
                X_base.columns.tolist(),
                X_val_full,
                y_val,
                "regressor",
            )
            logger.info("[Q-TRAIN] %s t+%s | features: %s → %s",
                        symbol, h, len(X_base.columns), len(selected_features))

            X_train = X_train_full[selected_features]
            X_val = X_val_full[selected_features]
            X_test = X_test_full[selected_features]

            # Determine version from existing artifacts
            existing = _find_existing_version(models_dir, symbol, h)
            version = (existing or 0) + 1

            horizon_result: Dict[str, Any] = {
                "status": "ok",
                "version": version,
                "n_features_original": len(X_base.columns),
                "n_features_selected": len(selected_features),
                "selected_features": selected_features,
                "best_params": best_params,
                "quantiles": {},
                "calibration": {},
                "artifact_paths": {},
            }

            # Collect test predictions for all quantiles → calibration
            test_preds: Dict[float, np.ndarray] = {}

            for q in QUANTILES:
                model, best_iter = _fit_quantile_model(
                    q=q,
                    best_params=best_params,
                    X_train=X_train,
                    y_train=y_train,
                    X_val=X_val,
                    y_val=y_val,
                    tcfg=tcfg,
                )

                train_pred_q = model.predict(X_train)
                val_pred_q = model.predict(X_val)
                test_pred_q = model.predict(X_test)
                test_preds[q] = test_pred_q

                # Pinball loss on test set
                pinball_test = _pinball_loss(q, y_test, test_pred_q)
                pinball_val = _pinball_loss(q, y_val, val_pred_q)

                qtag = _q_tag(q)
                artifact_name = f"xgb_quantile_{qtag}_t+{h}_{symbol}_v{version}.joblib"
                artifact_path = os.path.join(models_dir, artifact_name)

                joblib.dump(
                    {
                        "model": model,
                        "quantile": q,
                        "horizon": h,
                        "symbol": symbol,
                        "version": version,
                        "features_selected": selected_features,
                        "features_original": list(X_base.columns),
                        "best_params": best_params,
                        "n_estimators_best_iter": best_iter,
                        "metrics": {
                            "pinball_val": round(pinball_val, 6),
                            "pinball_test": round(pinball_test, 6),
                        },
                        "target": "log_return",
                        "dataset_version": dataset_version,
                        "trained_at": dt.datetime.now().isoformat(),
                    },
                    artifact_path,
                )

                horizon_result["quantiles"][qtag] = {
                    "pinball_val": round(pinball_val, 6),
                    "pinball_test": round(pinball_test, 6),
                    "n_estimators_best_iter": best_iter,
                }
                horizon_result["artifact_paths"][qtag] = artifact_path

                logger.info("[Q-TRAIN] %s t+%s %s | pinball_test=%.6f best_iter=%s",
                            symbol, h, qtag, pinball_test, best_iter)

            # Calibration: band containment on test set
            for lo_q, hi_q, expected_cov in _CALIBRATION_BANDS:
                if lo_q in test_preds and hi_q in test_preds:
                    actual_cov = _band_coverage(
                        y_test, test_preds[lo_q], test_preds[hi_q]
                    )
                    band_key = f"{_q_tag(lo_q)}_{_q_tag(hi_q)}"
                    horizon_result["calibration"][band_key] = {
                        "actual_coverage": round(actual_cov, 4),
                        "expected_coverage": expected_cov,
                        "coverage_gap": round(actual_cov - expected_cov, 4),
                    }
                    logger.info(
                        "[Q-CALIB] %s t+%s band [%s,%s] actual=%.3f expected=%.3f gap=%+.3f",
                        symbol, h, lo_q, hi_q, actual_cov, expected_cov,
                        actual_cov - expected_cov,
                    )

            summary["horizons"][h] = horizon_result

        except Exception as exc:
            logger.error("[Q-TRAIN] Failed %s t+%s: %s", symbol, h, exc, exc_info=True)
            summary["horizons"][h] = {"status": "failed", "reason": str(exc)}

        finally:
            # Drop temporary target column before next horizon iteration
            df.drop(columns=[f"log_ret_t+{h}"], errors="ignore", inplace=True)

    return summary


def _find_existing_version(models_dir: str, symbol: str, h: int) -> Optional[int]:
    """Return the highest existing version number for this (symbol, horizon) or None."""
    import re
    pattern = re.compile(
        rf"xgb_quantile_q\d+_t\+{h}_{re.escape(symbol)}_v(\d+)\.joblib"
    )
    versions = [
        int(m.group(1))
        for f in os.listdir(models_dir)
        if (m := pattern.match(f)) is not None
    ]
    return max(versions) if versions else None


def _pinball_loss(q: float, y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Mean pinball (quantile) loss."""
    diff = y_true - y_pred
    return float(np.mean(np.where(diff >= 0, q * diff, (q - 1) * diff)))


def batch_train_quantile(dataset_version: Optional[str] = None) -> None:
    """Train quantile models for all symbols in config."""
    cfg = load_stocks_config()
    symbols: List[str] = get_training_symbols(cfg)

    all_summaries = []
    for symbol in symbols:
        try:
            result = train_quantile_models(
                symbol=symbol, cfg=cfg, dataset_version=dataset_version
            )
            all_summaries.append(result)
        except Exception as exc:
            logger.error("[Q-BATCH] %s failed: %s", symbol, exc, exc_info=True)
            all_summaries.append({"symbol": symbol, "error": str(exc)})

    # Write a summary report
    logs_dir = Path(cfg["output_dir"]) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    report_path = logs_dir / f"quantile_training_report_{ts}.json"
    with open(report_path, "w") as f:
        json.dump(
            {"generated_at": dt.datetime.now().isoformat(), "results": all_summaries},
            f, indent=2,
        )
    logger.info("[Q-BATCH] Report written → %s", report_path)


if __name__ == "__main__":
    batch_train_quantile()
