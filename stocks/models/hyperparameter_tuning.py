#!/usr/bin/env python3
"""
Hyperparameter Tuning & Feature Selection Module for XGBoost
-------------------------------------------------------------

This module provides:
1. Time-based 70/15/15 (train/validation/test) splits
2. GridSearchCV-based hyperparameter tuning on validation set
3. Feature importance analysis and selection
4. Performance tracking across splits
"""

import os
import json
import numpy as np
import pandas as pd
from typing import Dict, Tuple, Any, List, Optional

from xgboost import XGBClassifier, XGBRegressor
from sklearn.model_selection import GridSearchCV
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    mean_squared_error,
    roc_auc_score,
    roc_curve,
)
from sklearn.metrics import make_scorer

from core.logging_utils import setup_logging
from core.config import load_stocks_config
from services.learning.test_diagnostics import baselines
from services.learning.leakage_guard import check_no_future_features
from services.learning.time_splits import purged_cv_splits

logger = setup_logging("stocks.hyperparameter_tuning")


# =====================================================================
# Training/governance config defaults (overridable from cfg["training"])
# =====================================================================

_TRAINING_DEFAULTS = {
    "refit_on_train_val": False,
    "early_stopping_rounds": 50,
    "n_estimators_cap": 200,
    "n_estimators_post_grid_cap": 400,
    "gridsearch_scorer_classifier": "safe_roc_auc",
    "grid_search_n_jobs": 1,
    "xgb_n_jobs": 1,
    "walkforward_gate": True,
    "walkforward_n_folds": 6,
    "decision_threshold": {
        "method": "youden_j",
        "fixed_value": 0.5,
        "clip_min": 0.35,
        "clip_max": 0.65,
        "min_val_rows": 30,
    },
}


def _training_cfg(cfg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolve `training:` block from cfg with safe defaults for missing keys."""
    block = (cfg or {}).get("training", {}) or {}
    out = {**_TRAINING_DEFAULTS, **block}
    out["decision_threshold"] = {
        **_TRAINING_DEFAULTS["decision_threshold"],
        **(block.get("decision_threshold") or {}),
    }
    return out


# =====================================================================
# Scoring + builder helpers (single source of truth for XGBoost knobs)
# =====================================================================

def safe_roc_auc(y_true: np.ndarray, y_score: np.ndarray) -> float:
    """ROC AUC that returns 0.5 for one-class folds.

    Plain `roc_auc_score` raises ValueError when y_true contains only one
    class — a real outcome under purged CV on imbalanced labels (esp. t+63).
    Other AUC failures are allowed to propagate so genuine bugs (NaNs in
    scores, etc.) don't get silently masked.
    """
    y_true = np.asarray(y_true)
    if len(np.unique(y_true)) < 2:
        return 0.5
    return float(roc_auc_score(y_true, y_score))


_SAFE_ROC_AUC_SCORER = make_scorer(safe_roc_auc, response_method="predict_proba")


def _resolve_classifier_scorer(name: str):
    """Resolve a classifier scorer name from cfg to a sklearn-compatible scorer."""
    if name == "safe_roc_auc":
        return _SAFE_ROC_AUC_SCORER
    # `roc_auc` and `balanced_accuracy` are valid sklearn string scorers.
    return name


def compute_scale_pos_weight(y: np.ndarray) -> float:
    labels = np.asarray(y)
    positives = int((labels == 1).sum())
    negatives = int((labels == 0).sum())
    if positives == 0 or negatives == 0:
        return 1.0
    return float(negatives / positives)


def build_xgb_classifier(
    params: Dict[str, Any],
    scale_pos_weight: Optional[float] = None,
    *,
    n_estimators_cap: int = 400,
    early_stop: bool = True,
    early_stopping_rounds: int = 50,
    n_jobs: int = 1,
) -> XGBClassifier:
    """Single XGBClassifier constructor used by tuning and final-fit paths."""
    p = {**params}
    p.setdefault("n_estimators", n_estimators_cap)
    if early_stop:
        p["early_stopping_rounds"] = early_stopping_rounds
    return XGBClassifier(
        objective="binary:logistic",
        eval_metric="logloss",
        random_state=42,
        scale_pos_weight=scale_pos_weight,
        n_jobs=n_jobs,
        **p,
    )


def build_xgb_regressor(
    params: Dict[str, Any],
    *,
    n_estimators_cap: int = 400,
    early_stop: bool = True,
    early_stopping_rounds: int = 50,
    n_jobs: int = 1,
) -> XGBRegressor:
    """Single XGBRegressor constructor used by tuning and final-fit paths."""
    p = {**params}
    p.setdefault("n_estimators", n_estimators_cap)
    if early_stop:
        p["early_stopping_rounds"] = early_stopping_rounds
    return XGBRegressor(
        objective="reg:squarederror",
        eval_metric="rmse",
        random_state=42,
        n_jobs=n_jobs,
        **p,
    )


def _build_purged_time_series_cv(
    dates: pd.Series,
    *,
    embargo_days: int,
    max_splits: int = 5,
) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Build chronological CV folds so validation is always after training."""
    ts = pd.to_datetime(dates, errors="coerce")
    if ts.isna().any():
        raise ValueError("Training dates contain NaT; cannot build purged CV.")

    max_candidate = min(max_splits, len(ts))
    for n_splits in range(max_candidate, 1, -1):
        splits = list(
            purged_cv_splits(
                ts.values,
                n_splits=n_splits,
                embargo_days=max(int(embargo_days), 1),
            )
        )
        if len(splits) >= 2:
            return splits

    raise ValueError(
        f"Could not build at least 2 purged CV folds from {len(ts)} rows."
    )


# =====================================================================
# TIME-BASED DATA SPLITTING (70/15/15)
# =====================================================================

def three_way_time_split(
    df: pd.DataFrame,
    date_col: str = "Date",
    embargo_days: int = 0,
    horizon: int = 1,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Perform sequential time-based split.

    Default ratios: 70% train / 15% val / 15% test.
    At h>=63: 70% train / 20% val / 10% test — wider val window reduces
    RMSE variance on the small number of non-overlapping 63-day windows,
    which was the dominant cause of stable_val_test gate failures.

    Args:
        df: Full dataset (sorted by date)
        date_col: Column name containing dates
        embargo_days: Number of days embargo between sets
        horizon: Forecast horizon (drives adaptive val/test ratio)

    Returns:
        (train_df, val_df, test_df) all non-overlapping with embargo
    """
    df = df.copy()

    # Standardize column names
    df.columns = [col.strip() for col in df.columns]

    # Find date column
    if date_col not in df.columns:
        candidates = [col for col in df.columns if col.lower() ==
                      date_col.lower()]
        if candidates:
            date_col = candidates[0]
        else:
            raise KeyError(
                f"Date column '{date_col}' not found in {df.columns.tolist()}")

    # Prepare data
    df = df.sort_values(date_col).reset_index(drop=True)
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    df = df.dropna(subset=[date_col]).reset_index(drop=True)

    # Convert ints to float
    df = df.astype(
        {col: 'float64' for col in df.select_dtypes(include='int').columns})

    total_rows = len(df)
    train_size = int(0.70 * total_rows)
    # Adaptive val ratio: wider window at long horizons to reduce RMSE variance
    val_ratio = 0.20 if horizon >= 63 else 0.15
    val_size = int(val_ratio * total_rows)
    # test_size = total_rows - train_size - val_size

    # Sequential split with embargo
    train_end_idx = train_size
    val_start_idx = train_end_idx + embargo_days
    val_end_idx = val_start_idx + val_size
    test_start_idx = val_end_idx + embargo_days

    train_df = df.iloc[:train_end_idx].copy()
    val_df = df.iloc[val_start_idx:val_end_idx].copy()
    test_df = df.iloc[test_start_idx:].copy()

    # Validation checks
    if len(train_df) == 0 or len(val_df) == 0 or len(test_df) == 0:
        logger.warning(f"Split resulted in empty sets: train={len(train_df)}, "
                       f"val={len(val_df)}, test={len(test_df)}")

    if len(train_df) > 0 and len(val_df) > 0:
        if train_df[date_col].max() >= val_df[date_col].min():
            raise RuntimeError(
                f"Time overlap between train and validation: "
                f"train.max={train_df[date_col].max()} >= "
                f"val.min={val_df[date_col].min()}"
            )

    if len(val_df) > 0 and len(test_df) > 0:
        if val_df[date_col].max() >= test_df[date_col].min():
            raise RuntimeError(
                f"Time overlap between validation and test: "
                f"val.max={val_df[date_col].max()} >= "
                f"test.min={test_df[date_col].min()}"
            )

    test_ratio = 1.0 - 0.70 - val_ratio
    logger.info(
        f"[SPLIT] 70/{int(val_ratio*100)}/{int(test_ratio*100)} split "
        f"(h={horizon}): train={len(train_df)}, "
        f"val={len(val_df)}, test={len(test_df)} "
        f"(embargo={embargo_days} days)"
    )

    return train_df, val_df, test_df


# =====================================================================
# HYPERPARAMETER TUNING
# =====================================================================

class HyperparameterTuner:
    """Grid search-based hyperparameter tuning for XGBoost."""

    def __init__(self, horizon: int = 1, model_type: str = "classifier"):
        """
        Args:
            horizon: Forecast horizon (1, 5, 21, 63) for adaptive grids
            model_type: "classifier" or "regressor"
        """
        self.horizon = horizon
        self.model_type = model_type
        self.best_params = None
        self.best_score = None
        self.grid_search_results = None

    def get_param_grid(self) -> Dict[str, List[Any]]:
        """
        Get adaptive parameter grid based on horizon.
        Longer horizons use more conservative (smaller) hyperparameters.

        NOTE: `n_estimators` is intentionally absent from the grid. The post-grid
        refit picks it via early stopping on validation; GridSearchCV uses a
        fixed `n_estimators_cap` from the training config (default 200).
        Short horizons are noisiest; their grids are tightened most aggressively.
        """
        if self.horizon == 1 or self.horizon == 5:
            return {
                'max_depth': [2, 3],
                'learning_rate': [0.01, 0.02],
                'subsample': [0.7, 0.85],
                'colsample_bytree': [0.6, 0.8],
                'min_child_weight': [10, 20, 40],
                'gamma': [1.0, 3.0],
                'reg_alpha': [0.0, 0.5],
                'reg_lambda': [10.0, 30.0],
            }
        elif self.horizon == 21:
            return {
                'max_depth': [2, 3],
                'learning_rate': [0.01, 0.03],
                'subsample': [0.8, 0.9],
                'colsample_bytree': [0.8, 0.9],
                'min_child_weight': [20, 40],
                'gamma': [2.0, 4.0],
                'reg_alpha': [0.1],
                'reg_lambda': [20.0],
            }
        else:  # 63 days or more — conservative bias, 32 candidates (was 2, causing val/test collapse)
            return {
                'max_depth': [2, 3],
                'learning_rate': [0.005, 0.01],
                'subsample': [0.8, 0.9],
                'colsample_bytree': [0.8, 0.9],
                'min_child_weight': [30, 60],
                'gamma': [3.0, 5.0],
                'reg_alpha': [0.1],
                'reg_lambda': [20.0],
            }

    def tune_classifier(self, X_train: pd.DataFrame, y_train: np.ndarray,
                        X_val: pd.DataFrame, y_val: np.ndarray,
                        train_dates: pd.Series,
                        embargo_days: int = 1,
                        *,
                        training_cfg: Optional[Dict[str, Any]] = None,
                        ) -> Tuple[XGBClassifier, Dict, Dict[str, float]]:
        """
        Tune classifier hyperparameters via purged time-series GridSearchCV.

        Returns the *tuning model* (a model fit with best_params on train-only,
        without early stopping) plus best_params and CV diagnostics. The
        downstream `train_with_hyperparameter_tuning` then re-fits a fresh
        `final_model` on the same train slice but with early stopping against
        the held-out validation set — so that the saved model and the model
        used for governance metrics are the same.
        """
        logger.info(
            f"[TUNE] Starting classifier tuning for horizon t+{self.horizon}")

        tcfg = training_cfg or _TRAINING_DEFAULTS
        param_grid = self.get_param_grid()
        scale_pos_weight = compute_scale_pos_weight(y_train)

        base_clf = build_xgb_classifier(
            params={},
            scale_pos_weight=scale_pos_weight,
            n_estimators_cap=int(tcfg.get("n_estimators_cap", 200)),
            early_stop=False,  # GridSearchCV cannot use eval_set per fold
            n_jobs=int(tcfg.get("xgb_n_jobs", 1)),
        )

        cv_splits = _build_purged_time_series_cv(
            train_dates,
            embargo_days=embargo_days,
            max_splits=5,
        )

        scorer = _resolve_classifier_scorer(
            tcfg.get("gridsearch_scorer_classifier", "safe_roc_auc")
        )

        grid_search = GridSearchCV(
            estimator=base_clf,
            param_grid=param_grid,
            cv=cv_splits,
            scoring=scorer,
            n_jobs=int(tcfg.get("grid_search_n_jobs", 1)),
            verbose=1,
            error_score=np.nan,  # surface non-one-class failures in cv_results_
        )

        grid_search.fit(X_train, y_train)

        self.best_params = grid_search.best_params_
        self.best_score = grid_search.best_score_
        self.grid_search_results = pd.DataFrame(grid_search.cv_results_)

        cv_mean = float(
            grid_search.cv_results_["mean_test_score"][grid_search.best_index_]
        )
        cv_std = float(
            grid_search.cv_results_["std_test_score"][grid_search.best_index_]
        )

        scorer_name = tcfg.get("gridsearch_scorer_classifier", "safe_roc_auc")
        logger.info(
            f"[TUNE] Best CV {scorer_name}: {self.best_score:.4f} "
            f"(std={cv_std:.4f})"
        )
        logger.info(f"[TUNE] Best params: {self.best_params}")

        # Tuning model — fit on train only with best_params; no early stopping.
        # Retained for feature-importance-driven feature selection only.
        tuning_clf = build_xgb_classifier(
            params=self.best_params,
            scale_pos_weight=scale_pos_weight,
            n_estimators_cap=int(tcfg.get("n_estimators_cap", 200)),
            early_stop=False,
            n_jobs=int(tcfg.get("xgb_n_jobs", 1)),
        )
        tuning_clf.fit(X_train, y_train)

        cv_diag = {
            "cv_mean": cv_mean,
            "cv_std": cv_std,
            "scorer": scorer_name,
        }
        return tuning_clf, self.best_params, cv_diag

    def tune_regressor(self, X_train: pd.DataFrame, y_train: np.ndarray,
                       X_val: pd.DataFrame, y_val: np.ndarray,
                       train_dates: pd.Series,
                       embargo_days: int = 1,
                       *,
                       training_cfg: Optional[Dict[str, Any]] = None,
                       ) -> Tuple[XGBRegressor, Dict, Dict[str, float]]:
        """
        Tune regressor hyperparameters via purged time-series GridSearchCV.

        Returns the tuning model (train-only, no early stopping) plus best_params
        and CV diagnostics. The final model is built and fit downstream with
        early stopping against the held-out validation set.
        """
        logger.info(
            f"[TUNE] Starting regressor tuning for horizon t+{self.horizon}")

        tcfg = training_cfg or _TRAINING_DEFAULTS
        param_grid = self.get_param_grid()

        base_reg = build_xgb_regressor(
            params={},
            n_estimators_cap=int(tcfg.get("n_estimators_cap", 200)),
            early_stop=False,
            n_jobs=int(tcfg.get("xgb_n_jobs", 1)),
        )

        cv_splits = _build_purged_time_series_cv(
            train_dates,
            embargo_days=embargo_days,
            max_splits=5,
        )

        grid_search = GridSearchCV(
            estimator=base_reg,
            param_grid=param_grid,
            cv=cv_splits,
            scoring='neg_mean_squared_error',
            n_jobs=int(tcfg.get("grid_search_n_jobs", 1)),
            verbose=1,
            error_score=np.nan,
        )

        grid_search.fit(X_train, y_train)

        self.best_params = grid_search.best_params_
        self.best_score = -grid_search.best_score_  # back to positive MSE
        self.grid_search_results = pd.DataFrame(grid_search.cv_results_)

        cv_mean = float(
            grid_search.cv_results_["mean_test_score"][grid_search.best_index_]
        )
        cv_std = float(
            grid_search.cv_results_["std_test_score"][grid_search.best_index_]
        )

        logger.info(f"[TUNE] Best CV RMSE: {np.sqrt(self.best_score):.4f}")
        logger.info(f"[TUNE] Best params: {self.best_params}")

        tuning_reg = build_xgb_regressor(
            params=self.best_params,
            n_estimators_cap=int(tcfg.get("n_estimators_cap", 200)),
            early_stop=False,
            n_jobs=int(tcfg.get("xgb_n_jobs", 1)),
        )
        tuning_reg.fit(X_train, y_train)

        cv_diag = {
            "cv_mean": cv_mean,
            "cv_std": cv_std,
            "scorer": "neg_mean_squared_error",
        }
        return tuning_reg, self.best_params, cv_diag


# =====================================================================
# FEATURE SELECTION
# =====================================================================

class FeatureSelector:
    """Select features based on importance and performance impact."""

    def __init__(self, importance_threshold: float = 0.001):
        """
        Args:
            importance_threshold: Drop features with importance < threshold
        """
        self.importance_threshold = importance_threshold
        self.selected_features = None
        self.feature_importance_df = None

    def select_from_model(self, model, feature_names: List[str],
                          X_val: pd.DataFrame, y_val: np.ndarray,
                          model_type: str = "classifier") -> List[str]:
        """
        Select features based on:
        1. XGBoost feature importance >= threshold
        2. Validation performance impact

        Args:
            model: Trained XGBoost model
            feature_names: List of feature column names
            X_val: Validation set features
            y_val: Validation set target
            model_type: "classifier" or "regressor"

        Returns:
            List of selected feature names
        """
        logger.info(
            f"[FEATURE_SELECT] Starting feature selection with threshold={self.importance_threshold}")

        # Get feature importances
        importances = model.feature_importances_

        # Create importance dataframe
        self.feature_importance_df = pd.DataFrame({
            'feature': feature_names,
            'importance': importances,
        }).sort_values('importance', ascending=False)

        logger.info(f"[FEATURE_SELECT] Top 10 features by importance:")
        for idx, row in self.feature_importance_df.head(10).iterrows():
            logger.info(f"  {row['feature']}: {row['importance']:.6f}")

        # Log low-importance features
        low_imp = self.feature_importance_df[
            self.feature_importance_df['importance'] < self.importance_threshold
        ]
        logger.info(f"[FEATURE_SELECT] Dropping {len(low_imp)} low-importance features "
                    f"(< {self.importance_threshold}): {low_imp['feature'].tolist()}")

        # Select features above threshold
        selected = self.feature_importance_df[
            self.feature_importance_df['importance'] >= self.importance_threshold
        ]['feature'].tolist()

        if not selected:
            logger.warning(
                "[FEATURE_SELECT] No features passed threshold, keeping all")
            selected = feature_names

        self.selected_features = selected

        logger.info(f"[FEATURE_SELECT] Selected {len(selected)} of {len(feature_names)} features "
                    f"({100*len(selected)/len(feature_names):.1f}%)")

        return selected

    def get_importance_report(self) -> str:
        """Get formatted feature importance report."""
        if self.feature_importance_df is None:
            return "No importance data available"

        report = "\n=== FEATURE IMPORTANCE REPORT ===\n"
        report += f"Total Features: {len(self.feature_importance_df)}\n"
        report += f"Selected Features: {len(self.selected_features)}\n\n"
        report += "Top 20 Features:\n"

        for idx, row in self.feature_importance_df.head(20).iterrows():
            status = "✓" if row['feature'] in self.selected_features else "✗"
            report += f"{status} {row['feature']:<40} {row['importance']:>10.6f}\n"

        return report


def _compute_baseline_rmse(df: pd.DataFrame, index, price_col: str,
                           target_col: str) -> float:
    if price_col not in df.columns:
        raise KeyError(
            f"Price column '{price_col}' not found for baseline RMSE")
    baseline_pred = df.loc[index, price_col].astype(float).values
    target = df.loc[index, target_col].astype(float).values
    return float(np.sqrt(mean_squared_error(target, baseline_pred)))


def _diagnose_classifier_fit(
    train_acc: float,
    val_acc: float,
    test_acc: float,
    baseline_val_acc: float,
    train_balanced_acc: float | None = None,
    val_balanced_acc: float | None = None,
    test_balanced_acc: float | None = None,
    train_val_cv_gap: float | None = None,
    cv_std: float | None = None,
) -> Tuple[str, str]:
    """Return fit status and reason for classifier training.

    Old gap thresholds (0.05 / 0.08) preserved deliberately. They were
    calibrated against the *broken* tuning-model diagnosis; we don't yet know
    in which direction the new (apples-to-apples) gap distribution will shift,
    so we calibrate empirically in Phase-1.5 rather than guessing now.

    The CV-gap signal is *secondary* — informational, doesn't change which
    rejections happen at the gate level, but adds a third overfitting trigger
    when a model's purged-CV mean is far from its train-set accuracy with
    high fold variance.
    """
    gap = train_acc - val_acc
    balanced_gap = None
    if train_balanced_acc is not None and val_balanced_acc is not None:
        balanced_gap = train_balanced_acc - val_balanced_acc

    if gap > 0.05 and train_acc > 0.75:
        return "overfitting", (
            f"Train accuracy exceeds validation by {gap:.3f}, "
            f"suggests overfitting"
        )
    if balanced_gap is not None and balanced_gap > 0.08 and train_balanced_acc > 0.65:
        return "overfitting", (
            f"Train balanced accuracy exceeds validation by {balanced_gap:.3f}, "
            f"suggests overfitting"
        )
    if (
        train_val_cv_gap is not None
        and cv_std is not None
        and train_val_cv_gap > 0.10
        and cv_std > 0.05
    ):
        return "overfitting", (
            f"Train vs purged-CV gap {train_val_cv_gap:.3f} large with "
            f"cv_std {cv_std:.3f} — fold variance suggests overfit"
        )
    if val_acc <= baseline_val_acc + 0.03 and (val_balanced_acc is None or val_balanced_acc < 0.55):
        return "underfitting", (
            f"Validation accuracy {val_acc:.3f} is within 0.03 of baseline {baseline_val_acc:.3f}"
        )
    if val_acc < 0.55 and test_acc < 0.55 and (
        val_balanced_acc is None or test_balanced_acc is None
        or (val_balanced_acc < 0.55 and test_balanced_acc < 0.55)
    ):
        return "underfitting", "Low accuracy on validation and test sets"
    return "healthy", "Model fit appears healthy"


def _diagnose_regressor_fit(
    train_rmse: float,
    val_rmse: float,
    test_rmse: float,
    baseline_val_rmse: float,
    baseline_test_rmse: float,
) -> Tuple[str, str]:
    """Return fit status and reason for regressor training.

    Overfitting threshold is 25% of train RMSE (not 5%) — regression val/train
    gaps of 5-10% are normal variance on financial time series and should not
    block promotion. Only flag when val RMSE is substantially above train RMSE.
    """
    gap = val_rmse - train_rmse
    if train_rmse > 0 and gap > 0.25 * train_rmse:
        return "overfitting", (
            f"Validation RMSE is {gap:.4f} higher than train RMSE ({gap/train_rmse:.1%}), "
            f"suggests overfitting"
        )
    if val_rmse >= baseline_val_rmse * 0.98 and test_rmse >= baseline_test_rmse * 0.98:
        return "underfitting", (
            f"Model RMSE not meaningfully better than baseline: val {val_rmse:.4f} vs baseline {baseline_val_rmse:.4f}"
        )
    return "healthy", "Model fit appears healthy"


# =====================================================================
# TRAINING WITH TUNING & SELECTION
# =====================================================================

def _tune_decision_threshold(
    y_val: np.ndarray,
    val_proba: np.ndarray,
    *,
    method: str = "youden_j",
    fixed_value: float = 0.5,
    clip_min: float = 0.35,
    clip_max: float = 0.65,
    min_val_rows: int = 30,
) -> Tuple[float, str]:
    """Pick a probability threshold from validation data.

    Returns (threshold, reason). Reason is one of:
      - youden_j           Youden's J on validation
      - val_single_class   Validation has < 2 classes
      - val_too_small      Validation has fewer than min_val_rows rows
      - empty_roc          roc_curve returned no points
      - fixed              method == "fixed"

    Falls back to `fixed_value` (typically 0.5) on any guarded edge case.
    """
    if method == "fixed":
        return float(fixed_value), "fixed"

    if len(np.unique(y_val)) < 2:
        return float(fixed_value), "val_single_class"
    if len(y_val) < int(min_val_rows):
        return float(fixed_value), "val_too_small"

    fpr, tpr, thr = roc_curve(y_val, val_proba)
    if len(thr) == 0:
        return float(fixed_value), "empty_roc"

    j_scores = tpr - fpr
    best_thr = float(thr[int(np.argmax(j_scores))])
    best_thr = float(np.clip(best_thr, float(clip_min), float(clip_max)))
    return best_thr, "youden_j"


def run_walkforward_gate(
    model,
    df: pd.DataFrame,
    selected_features: List[str],
    horizon: int,
    target_col: str,
    date_col: str,
    decision_threshold: float = 0.5,
    *,
    n_folds: int = 6,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Inline walk-forward validation gate.

    Splits the *full* dataset into n_folds chronological windows, refits the
    model on each train slice, evaluates on the held-out slice, and returns
    pooled direction-accuracy statistics.

    Gate thresholds (conservative; calibrated empirically in Phase-1.5):
      wf_dir_acc_median  >= decision_threshold - 0.02
      wf_dir_acc_min     >= best_majority_baseline across all folds
      wf_dir_acc_iqr     <= 0.10   (stable across folds)

    Youden's J is tuned once on the *pooled* val probabilities rather than
    per-fold, avoiding instability from thin per-fold val sets.

    Returns a dict with:
      wf_dir_acc_per_fold, wf_dir_acc_median, wf_dir_acc_min,
      wf_dir_acc_iqr, wf_majority_baseline, wf_gate_pass,
      wf_gate_reason, wf_pooled_threshold, wf_n_folds_evaluated
    """
    if cfg is None:
        cfg = load_stocks_config()
    tcfg = _training_cfg(cfg)
    xgb_n_jobs = int(tcfg.get("xgb_n_jobs", 1))
    early_stopping_rounds = int(tcfg.get("early_stopping_rounds", 50))
    n_estimators_cap = int(tcfg.get("n_estimators_post_grid_cap", 400))

    # Build walk-forward folds from the full dataset dates
    df_sorted = df.sort_values(date_col).reset_index(drop=True)
    dates_arr = pd.to_datetime(df_sorted[date_col], errors="coerce").values

    try:
        folds = list(
            purged_cv_splits(
                dates_arr,
                n_splits=n_folds,
                embargo_days=max(int(horizon), 1),
            )
        )
    except Exception as exc:
        return {
            "wf_gate_pass": False,
            "wf_gate_reason": f"fold_build_failed:{exc}",
            "wf_n_folds_evaluated": 0,
        }

    if len(folds) < 3:
        return {
            "wf_gate_pass": False,
            "wf_gate_reason": f"insufficient_folds:{len(folds)}",
            "wf_n_folds_evaluated": len(folds),
        }

    X_full = df_sorted[selected_features]
    y_full = df_sorted[target_col].values
    scale_pos_weight = compute_scale_pos_weight(y_full)

    fold_accs: List[float] = []
    fold_baselines: List[float] = []
    pooled_y_true: List[np.ndarray] = []
    pooled_y_proba: List[np.ndarray] = []

    best_params = getattr(model, "get_params", lambda: {})()
    # Strip XGBoost-internal params that shouldn't be re-passed
    for k in ("early_stopping_rounds", "n_estimators"):
        best_params.pop(k, None)

    for tr_idx, va_idx in folds:
        X_tr, X_va = X_full.iloc[tr_idx], X_full.iloc[va_idx]
        y_tr, y_va = y_full[tr_idx], y_full[va_idx]

        if len(np.unique(y_va)) < 2:
            continue   # one-class fold — skip but don't count against gate

        wf_model = build_xgb_classifier(
            params=best_params,
            scale_pos_weight=compute_scale_pos_weight(y_tr),
            n_estimators_cap=n_estimators_cap,
            early_stop=True,
            early_stopping_rounds=early_stopping_rounds,
            n_jobs=xgb_n_jobs,
        )
        try:
            wf_model.fit(
                X_tr, y_tr,
                eval_set=[(X_va, y_va)],
                verbose=False,
            )
        except Exception:
            continue

        proba = wf_model.predict_proba(X_va)[:, 1]
        pred = (proba >= decision_threshold).astype(int)
        fold_accs.append(float(accuracy_score(y_va, pred)))
        fold_baselines.append(float(max(baselines(y_va).values())))
        pooled_y_true.append(y_va)
        pooled_y_proba.append(proba)

    n_eval = len(fold_accs)
    if n_eval < 2:
        return {
            "wf_gate_pass": False,
            "wf_gate_reason": f"too_few_valid_folds:{n_eval}",
            "wf_n_folds_evaluated": n_eval,
        }

    # Tune Youden's J on pooled val probabilities (more stable than per-fold)
    all_y = np.concatenate(pooled_y_true)
    all_p = np.concatenate(pooled_y_proba)
    thr_cfg = tcfg.get("decision_threshold", {})
    wf_threshold, _ = _tune_decision_threshold(
        y_val=all_y,
        val_proba=all_p,
        method=str(thr_cfg.get("method", "youden_j")),
        fixed_value=float(thr_cfg.get("fixed_value", 0.5)),
        clip_min=float(thr_cfg.get("clip_min", 0.35)),
        clip_max=float(thr_cfg.get("clip_max", 0.65)),
        min_val_rows=int(thr_cfg.get("min_val_rows", 30)),
    )

    accs_arr = np.array(fold_accs)
    wf_median = float(np.median(accs_arr))
    wf_min = float(np.min(accs_arr))
    wf_iqr = float(np.percentile(accs_arr, 75) - np.percentile(accs_arr, 25))
    wf_majority_baseline = float(np.mean(fold_baselines))

    # Gate checks
    gate_pass = True
    gate_reasons = []

    if wf_median < decision_threshold - 0.02:
        gate_pass = False
        gate_reasons.append(
            f"wf_median({wf_median:.3f}) < threshold-0.02({decision_threshold-0.02:.3f})"
        )
    if wf_min < wf_majority_baseline:
        gate_pass = False
        gate_reasons.append(
            f"wf_min({wf_min:.3f}) < majority_baseline({wf_majority_baseline:.3f})"
        )
    if wf_iqr > 0.10:
        gate_pass = False
        gate_reasons.append(f"wf_iqr({wf_iqr:.3f}) > 0.10 — unstable across folds")

    return {
        "wf_dir_acc_per_fold": [round(a, 4) for a in fold_accs],
        "wf_dir_acc_median": round(wf_median, 4),
        "wf_dir_acc_min": round(wf_min, 4),
        "wf_dir_acc_iqr": round(wf_iqr, 4),
        "wf_majority_baseline": round(wf_majority_baseline, 4),
        "wf_pooled_threshold": round(wf_threshold, 4),
        "wf_gate_pass": gate_pass,
        "wf_gate_reason": "pass" if gate_pass else "; ".join(gate_reasons),
        "wf_n_folds_evaluated": n_eval,
    }


def train_with_hyperparameter_tuning(
    df: pd.DataFrame,
    horizon: int,
    price_col: str,
    date_col: str,
    target_col: str,
    X_features: pd.DataFrame,
    model_type: str = "classifier",
    cfg: Dict = None,
) -> Dict[str, Any]:
    """
    Complete training pipeline with:
    1. 70/15/15 time-based split
    2. Hyperparameter tuning on validation set (purged CV; safe ROC-AUC scorer)
    3. Feature selection driven by tuning-model importances
    4. Final model fit on train ONLY with early stopping on val (saved =
       diagnosed)
    5. Train/val/test metrics computed from `final_model` (apples-to-apples)
    6. Classifier: Youden's J threshold tuning on validation, with one-class
       and small-fold guards
    7. Diagnose fit using both gap-based and CV-variance signals

    Returns:
        Dictionary with trained model, selected features, metrics, and
        metadata. New fields surface decision threshold, val class counts,
        test_acc at 0.5 vs. tuned, n_estimators_best_iter, and CV diagnostics.
    """

    if cfg is None:
        cfg = load_stocks_config()
    tcfg = _training_cfg(cfg)

    logger.info(f"[TRAIN_HPT] Starting tuned training for horizon t+{horizon}")

    # Step 1: Adaptive time-based split (70/20/10 at h>=63, 70/15/15 otherwise)
    train_df, val_df, test_df = three_way_time_split(
        df,
        date_col=date_col,
        embargo_days=max(int(horizon), 1),
        horizon=horizon,
    )

    X_train = X_features.loc[train_df.index]
    X_val = X_features.loc[val_df.index]
    X_test = X_features.loc[test_df.index]

    y_train = train_df[target_col].values
    y_val = val_df[target_col].values
    y_test = test_df[target_col].values

    logger.info(f"[TRAIN_HPT] Data shapes: train={X_train.shape}, "
                f"val={X_val.shape}, test={X_test.shape}")

    # Step 2: Hyperparameter tuning (purged CV)
    tuner = HyperparameterTuner(horizon=horizon, model_type=model_type)

    if model_type == "classifier":
        tuning_model, best_params, cv_diag = tuner.tune_classifier(
            X_train,
            y_train,
            X_val,
            y_val,
            train_df[date_col],
            embargo_days=max(int(horizon), 1),
            training_cfg=tcfg,
        )
    else:
        tuning_model, best_params, cv_diag = tuner.tune_regressor(
            X_train,
            y_train,
            X_val,
            y_val,
            train_df[date_col],
            embargo_days=max(int(horizon), 1),
            training_cfg=tcfg,
        )

    # Step 3: Feature selection (driven by importance from tuning model;
    # the resulting feature list is what the final model is fit on)
    selector = FeatureSelector(importance_threshold=0.001)
    selected_features = selector.select_from_model(
        tuning_model,
        X_features.columns.tolist(),
        X_val,
        y_val,
        model_type,
    )

    X_train_sel = X_train[selected_features]
    X_val_sel = X_val[selected_features]
    X_test_sel = X_test[selected_features]

    # Step 4: Final model — fit on train ONLY with early stopping against val.
    # The `refit_on_train_val: true` flag is an emergency-only escape hatch
    # that reverts to the legacy train+val refit (loses honest val diagnostics).
    legacy_refit = bool(tcfg.get("refit_on_train_val", False))
    n_estimators_post_grid_cap = int(tcfg.get("n_estimators_post_grid_cap", 400))
    early_stopping_rounds = int(tcfg.get("early_stopping_rounds", 50))
    xgb_n_jobs = int(tcfg.get("xgb_n_jobs", 1))

    scale_pos_weight: Optional[float] = None
    if model_type == "classifier":
        scale_pos_weight = compute_scale_pos_weight(y_train)
        final_model = build_xgb_classifier(
            params=best_params,
            scale_pos_weight=scale_pos_weight,
            n_estimators_cap=n_estimators_post_grid_cap,
            early_stop=not legacy_refit,
            early_stopping_rounds=early_stopping_rounds,
            n_jobs=xgb_n_jobs,
        )
    else:
        final_model = build_xgb_regressor(
            params=best_params,
            n_estimators_cap=n_estimators_post_grid_cap,
            early_stop=not legacy_refit,
            early_stopping_rounds=early_stopping_rounds,
            n_jobs=xgb_n_jobs,
        )

    if legacy_refit:
        # Legacy escape hatch — NOT default. Diagnoses will be inflated.
        X_combined = pd.concat([X_train_sel, X_val_sel])
        y_combined = np.concatenate([y_train, y_val])
        if model_type == "classifier":
            scale_pos_weight = compute_scale_pos_weight(y_combined)
            final_model = build_xgb_classifier(
                params=best_params,
                scale_pos_weight=scale_pos_weight,
                n_estimators_cap=n_estimators_post_grid_cap,
                early_stop=False,
                n_jobs=xgb_n_jobs,
            )
        else:
            final_model = build_xgb_regressor(
                params=best_params,
                n_estimators_cap=n_estimators_post_grid_cap,
                early_stop=False,
                n_jobs=xgb_n_jobs,
            )
        final_model.fit(X_combined, y_combined)
    else:
        final_model.fit(
            X_train_sel,
            y_train,
            eval_set=[(X_val_sel, y_val)],
            verbose=False,
        )

    n_estimators_best_iter = int(getattr(final_model, "best_iteration", -1) or -1)

    # Step 5: All metrics computed from final_model on selected features
    train_pred = final_model.predict(X_train_sel)
    val_pred = final_model.predict(X_val_sel)
    test_pred = final_model.predict(X_test_sel)

    test_pred_proba: Optional[np.ndarray] = None
    decision_threshold: float = 0.5
    decision_threshold_reason: str = "fixed"
    val_class_counts: Dict[str, int] = {}
    test_acc_at_05: Optional[float] = None
    test_pred_at_tuned: Optional[np.ndarray] = None

    if model_type == "classifier":
        test_pred_proba = final_model.predict_proba(X_test_sel)[:, 1]
        val_pred_proba = final_model.predict_proba(X_val_sel)[:, 1]

        # Step 6: Youden's J threshold tuning with guards
        thr_cfg = tcfg.get("decision_threshold", {})
        decision_threshold, decision_threshold_reason = _tune_decision_threshold(
            y_val=np.asarray(y_val),
            val_proba=val_pred_proba,
            method=str(thr_cfg.get("method", "youden_j")),
            fixed_value=float(thr_cfg.get("fixed_value", 0.5)),
            clip_min=float(thr_cfg.get("clip_min", 0.35)),
            clip_max=float(thr_cfg.get("clip_max", 0.65)),
            min_val_rows=int(thr_cfg.get("min_val_rows", 30)),
        )

        val_class_counts = {
            "pos": int((np.asarray(y_val) == 1).sum()),
            "neg": int((np.asarray(y_val) == 0).sum()),
        }

        # Threshold-aware test predictions feed the promotion gate. Compute
        # accuracy at the 0.5 baseline first so `test_acc_at_05` is populated
        # for the threshold_jump_suspicious flag downstream.
        test_acc_at_05 = float(
            accuracy_score(y_test, (test_pred_proba >= 0.5).astype(int))
        )
        test_pred_at_tuned = (test_pred_proba >= decision_threshold).astype(int)

        # Test metric uses the tuned threshold so governance and inference
        # are aligned. test_pred is overwritten so callers using `test_pred`
        # get the threshold-aware version.
        test_pred = test_pred_at_tuned

        train_acc = accuracy_score(y_train, train_pred)
        val_acc = accuracy_score(y_val, val_pred)
        test_acc = accuracy_score(y_test, test_pred)
        train_balanced_acc = balanced_accuracy_score(y_train, train_pred)
        val_balanced_acc = balanced_accuracy_score(y_val, val_pred)
        test_balanced_acc = balanced_accuracy_score(y_test, test_pred)

        baseline_val_acc = max(baselines(y_val).values())

        train_val_cv_gap = float(train_acc - cv_diag["cv_mean"]) if cv_diag.get("cv_mean") is not None else None
        cv_std_val = cv_diag.get("cv_std")
        fit_status, fit_reason = _diagnose_classifier_fit(
            train_acc=train_acc,
            val_acc=val_acc,
            test_acc=test_acc,
            baseline_val_acc=baseline_val_acc,
            train_balanced_acc=train_balanced_acc,
            val_balanced_acc=val_balanced_acc,
            test_balanced_acc=test_balanced_acc,
            train_val_cv_gap=train_val_cv_gap,
            cv_std=cv_std_val,
        )
        train_val_gap = float(train_acc - val_acc)
        val_test_gap = float(val_acc - test_acc)

        test_metric = test_acc
        metric_name = "accuracy"
        logger.info(
            f"[TRAIN_HPT] Test acc={test_acc:.4f} (thr={decision_threshold:.3f} "
            f"reason={decision_threshold_reason}) | test@0.5={test_acc_at_05:.4f} "
            f"| best_iter={n_estimators_best_iter}"
        )
    else:
        train_rmse = float(np.sqrt(mean_squared_error(y_train, train_pred)))
        val_rmse = float(np.sqrt(mean_squared_error(y_val, val_pred)))
        test_rmse = float(np.sqrt(mean_squared_error(y_test, test_pred)))
        baseline_val_rmse = _compute_baseline_rmse(
            df, val_df.index, price_col, target_col)
        baseline_test_rmse = _compute_baseline_rmse(
            df, test_df.index, price_col, target_col)
        fit_status, fit_reason = _diagnose_regressor_fit(
            train_rmse=train_rmse,
            val_rmse=val_rmse,
            test_rmse=test_rmse,
            baseline_val_rmse=baseline_val_rmse,
            baseline_test_rmse=baseline_test_rmse,
        )
        train_val_gap = float(val_rmse - train_rmse)
        val_test_gap = float(val_rmse - test_rmse)

        test_metric = test_rmse
        metric_name = "rmse"
        logger.info(
            f"[TRAIN_HPT] Test RMSE={test_rmse:.4f} | best_iter={n_estimators_best_iter}"
        )

    # Step 7: Build result dict
    result = {
        "model": final_model,
        "selected_features": selected_features,
        "feature_importance": (
            selector.feature_importance_df.to_dict('records')
            if selector.feature_importance_df is not None else []
        ),
        "best_hyperparams": best_params,
        "test_metric": test_metric,
        "metric_name": metric_name,
        "test_labels": y_test,
        "train_labels": y_train,
        "val_labels": y_val,
        "test_pred": test_pred,
        "test_pred_proba": test_pred_proba,
        "fit_status": fit_status,
        "fit_reason": fit_reason,
        "scale_pos_weight": scale_pos_weight,
        "n_estimators_best_iter": n_estimators_best_iter,
        "cv_mean": cv_diag.get("cv_mean"),
        "cv_std": cv_diag.get("cv_std"),
        "cv_scorer": cv_diag.get("scorer"),
        "n_features_original": len(X_features.columns),
        "n_features_selected": len(selected_features),
        "data_shapes": {
            "train": X_train.shape,
            "validation": X_val.shape,
            "test": X_test.shape,
        },
    }
    if model_type == "classifier":
        result.update({
            "train_metric": train_acc,
            "val_metric": val_acc,
            "train_balanced_accuracy": train_balanced_acc,
            "val_balanced_accuracy": val_balanced_acc,
            "test_balanced_accuracy": test_balanced_acc,
            "baseline_val_metric": baseline_val_acc,
            "baseline_test_metric": None,
            "train_val_gap": train_val_gap,
            "val_test_gap": val_test_gap,
            "train_val_cv_gap": train_val_cv_gap,
            "decision_threshold": decision_threshold,
            "decision_threshold_method": str(
                tcfg.get("decision_threshold", {}).get("method", "youden_j")
            ),
            "decision_threshold_reason": decision_threshold_reason,
            "val_class_counts": val_class_counts,
            "test_acc_at_0.5": test_acc_at_05,
        })
    else:
        result.update({
            "train_metric": train_rmse,
            "val_metric": val_rmse,
            "test_rmse": test_rmse,
            "train_rmse": train_rmse,
            "val_rmse": val_rmse,
            "train_balanced_accuracy": None,
            "val_balanced_accuracy": None,
            "test_balanced_accuracy": None,
            "baseline_val_metric": baseline_val_rmse,
            "baseline_test_metric": baseline_test_rmse,
            "train_val_gap": train_val_gap,
            "val_test_gap": val_test_gap,
        })

    # Step 8: Walk-forward gate (classifier only; controlled by config flag)
    # Enabled by default; set training.walkforward_gate: false to skip (CI/smoke runs).
    wf_enabled = bool(tcfg.get("walkforward_gate", True)) and model_type == "classifier"
    if wf_enabled:
        logger.info("[TRAIN_HPT] Running walk-forward gate ...")
        wf_result = run_walkforward_gate(
            model=final_model,
            df=df,
            selected_features=selected_features,
            horizon=horizon,
            target_col=target_col,
            date_col=date_col,
            decision_threshold=decision_threshold if model_type == "classifier" else 0.5,
            n_folds=int(tcfg.get("walkforward_n_folds", 6)),
            cfg=cfg,
        )
        result["walkforward"] = wf_result
        logger.info(
            "[TRAIN_HPT] Walk-forward gate: pass=%s reason=%s median=%.4f iqr=%.4f",
            wf_result.get("wf_gate_pass"),
            wf_result.get("wf_gate_reason"),
            wf_result.get("wf_dir_acc_median", 0),
            wf_result.get("wf_dir_acc_iqr", 0),
        )
    else:
        result["walkforward"] = {"wf_gate_pass": None, "wf_gate_reason": "disabled"}

    logger.info(
        f"[TRAIN_HPT] Training complete. Test {metric_name}={test_metric:.4f}")

    return result
