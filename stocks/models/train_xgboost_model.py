import os
import joblib
import pandas as pd
import numpy as np
from typing import Any, Dict, Union
from pathlib import Path
from xgboost import XGBClassifier, XGBRegressor
from sklearn.metrics import accuracy_score, mean_squared_error
from services.learning.test_diagnostics import (
    classification_metrics,
    compute_label_stats,
    baselines,
    confusion,
    shuffle_check,
    split_label_diagnostics,
)
from services.learning.model_registry import register_model, load_registry
from core.config import load_stocks_config, get_training_symbols
from core.logging_utils import setup_logging
from services.learning.leakage_guard import check_no_future_features, check_accuracy_sanity

# NEW: for performance logging + registry
from services.learning.performance_tracker import THRESHOLDS
import datetime as dt
import json
from services.learning.leakage_guard import (
    check_no_future_features,
    check_accuracy_sanity,
    strip_target_like_columns,
)
from services.learning.registry_utils import _load_best_models, update_registry
from services.learning.time_splits import purged_cv_splits

# NEW: Hyperparameter tuning and feature selection
from stocks.models.hyperparameter_tuning import (
    train_with_hyperparameter_tuning,
    three_way_time_split,
)
from stocks.data_validation.feature_target_hygiene import load_feature_target_health

logger = setup_logging("stocks.train_xgb")

PROMOTION_BASELINE_MARGIN = 0.02
PROMOTION_MAX_VAL_TEST_GAP = 0.15
PROMOTION_MAX_EVAL_MAJORITY_BASELINE = 0.80
PROMOTION_POLICY = "threshold_plus_beat_previous_plus_fit_baseline_stability"
# Absolute floor: model must exceed this accuracy AND beat best baseline by
# PROMOTION_BASELINE_MARGIN.  No promotion below these values regardless of
# `beats_previous`.
PROMOTION_ABSOLUTE_ACC_FLOOR = 0.55
# Promoted rows where dir_acc moves more than this from the 0.5 baseline are
# tagged for human review — Youden's J may have found an unstable operating
# point on a thin val slice. Non-blocking, observability only.
THRESHOLD_JUMP_SUSPICIOUS_DELTA = 0.05


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        result = float(value)
        if not np.isfinite(result):
            return default
        return result
    except (TypeError, ValueError):
        return default


def _promotion_reason(decision: Dict[str, Any]) -> str:
    if decision["promoted"]:
        return "promoted"
    reasons = []
    if not decision.get("meets_threshold", False):
        reasons.append("below_threshold")
    if not decision.get("beats_previous", False):
        reasons.append("did_not_beat_previous")
    if not decision.get("fit_healthy", False):
        # Distinguish overfit vs underfit so reports name the truly-limiting
        # gate instead of every weak model showing 'unhealthy_fit'.
        fit_status = decision.get("fit_status")
        if fit_status == "overfitting":
            reasons.append("unhealthy_fit_overfit")
        elif fit_status == "underfitting":
            reasons.append("weak_signal_underfit")
        else:
            reasons.append("unhealthy_fit")
    if not decision.get("beats_baseline", False):
        reasons.append("below_baseline_margin")
    if not decision.get("stable_val_test", False):
        reasons.append("unstable_val_test_gap")
    if not decision.get("eval_split_healthy", True):
        reasons.append("imbalanced_eval_split")
    return ",".join(reasons) if reasons else "not_promoted"


def _report_paths(cfg: dict) -> tuple[Path, Path, Path, Path]:
    logs_dir = Path(cfg["output_dir"]) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    timestamp = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    json_path = logs_dir / f"xgb_promotion_report_{timestamp}.json"
    csv_path = logs_dir / f"xgb_promotion_report_{timestamp}.csv"
    latest_json_path = logs_dir / "xgb_promotion_report_latest.json"
    latest_csv_path = logs_dir / "xgb_promotion_report_latest.csv"
    return json_path, csv_path, latest_json_path, latest_csv_path


def _target_health_for_symbol(cfg: dict, symbol: str) -> dict[str, Dict[str, Any]]:
    report = load_feature_target_health(cfg)
    for file_report in report.get("files", []):
        if file_report.get("symbol") == symbol:
            return file_report.get("targets", {})
    return {}


def _skipped_promotion_decision(
    *,
    symbol: str,
    horizon: int,
    reason: str,
    existing_entry: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    existing_entry = existing_entry or load_registry().get(
        f"{symbol}_xgb_t+{horizon}_specialized", {}
    )
    return {
        "symbol": symbol,
        "horizon": horizon,
        "candidate_version": None,
        "previous_version": _resolve_current_serving_version(existing_entry),
        "candidate_dir_acc": None,
        "previous_dir_acc": None,
        "threshold": _threshold_for_horizon(horizon),
        "meets_threshold": False,
        "beats_previous": False,
        "fit_healthy": False,
        "beats_baseline": False,
        "stable_val_test": False,
        "promoted": False,
        "outcome": "skipped",
        "reason": reason,
        "policy": PROMOTION_POLICY,
        "status": "skipped",
        "up_ratio": None,
        "n_test_samples": None,
        "baseline_up_acc": None,
        "baseline_down_acc": None,
        "baseline_prevdir_acc": None,
        "shuffle_acc": None,
        "tp": None,
        "tn": None,
        "fp": None,
        "fn": None,
        "train_acc": None,
        "val_acc": None,
        "train_val_gap": None,
        "val_test_gap": None,
        "fit_status": None,
        "fit_reason": None,
        "scale_pos_weight": None,
        "rmse_val": None,
        "error": None,
    }


def _write_batch_promotion_report(cfg: dict, decisions: list[Dict[str, Any]]) -> Dict[str, Any]:
    json_path, csv_path, latest_json_path, latest_csv_path = _report_paths(cfg)
    report_rows = []
    summary = {
        "total": len(decisions),
        "promoted": 0,
        "rejected": 0,
        "skipped": 0,
        "failed": 0,
    }

    for decision in decisions:
        outcome = decision.get("outcome", "unknown")
        if outcome == "promoted":
            summary["promoted"] += 1
        elif outcome == "rejected":
            summary["rejected"] += 1
        elif outcome == "skipped":
            summary["skipped"] += 1
        elif outcome == "failed":
            summary["failed"] += 1

        report_rows.append({
            "symbol": decision.get("symbol"),
            "horizon": decision.get("horizon"),
            "candidate_version": decision.get("candidate_version"),
            "previous_version": decision.get("previous_version"),
            "candidate_dir_acc": decision.get("candidate_dir_acc"),
            "previous_dir_acc": decision.get("previous_dir_acc"),
            "threshold": decision.get("threshold"),
            "meets_threshold": decision.get("meets_threshold"),
            "beats_previous": decision.get("beats_previous"),
            "fit_healthy": decision.get("fit_healthy"),
            "beats_baseline": decision.get("beats_baseline"),
            "best_baseline_acc": decision.get("best_baseline_acc"),
            "baseline_margin": decision.get("baseline_margin"),
            "stable_val_test": decision.get("stable_val_test"),
            "max_val_test_gap": decision.get("max_val_test_gap"),
            "absolute_val_test_gap": decision.get("absolute_val_test_gap"),
            "promoted": decision.get("promoted"),
            "outcome": outcome,
            "reason": decision.get("reason"),
            "policy": decision.get("policy"),
            "status": decision.get("status"),
            "up_ratio": decision.get("up_ratio"),
            "n_test_samples": decision.get("n_test_samples"),
            "baseline_up_acc": decision.get("baseline_up_acc"),
            "baseline_down_acc": decision.get("baseline_down_acc"),
            "baseline_prevdir_acc": decision.get("baseline_prevdir_acc"),
            "shuffle_acc": decision.get("shuffle_acc"),
            "tp": decision.get("tp"),
            "tn": decision.get("tn"),
            "fp": decision.get("fp"),
            "fn": decision.get("fn"),
            "train_acc": decision.get("train_acc"),
            "val_acc": decision.get("val_acc"),
            "train_val_gap": decision.get("train_val_gap"),
            "val_test_gap": decision.get("val_test_gap"),
            "fit_status": decision.get("fit_status"),
            "fit_reason": decision.get("fit_reason"),
            "clf_fit_status": decision.get("clf_fit_status"),
            "clf_fit_reason": decision.get("clf_fit_reason"),
            "reg_fit_status": decision.get("reg_fit_status"),
            "reg_fit_reason": decision.get("reg_fit_reason"),
            "reg_train_rmse": decision.get("reg_train_rmse"),
            "reg_val_rmse": decision.get("reg_val_rmse"),
            "reg_test_rmse": decision.get("reg_test_rmse"),
            "dir_acc_test": decision.get("dir_acc_test"),
            "dir_acc_threshold_used": decision.get("dir_acc_threshold_used"),
            "metric_split": decision.get("metric_split"),
            "decision_threshold": decision.get("decision_threshold"),
            "decision_threshold_method": decision.get("decision_threshold_method"),
            "decision_threshold_reason": decision.get("decision_threshold_reason"),
            "val_class_counts": decision.get("val_class_counts"),
            "test_acc_at_0.5": decision.get("test_acc_at_0.5"),
            "threshold_jump": decision.get("threshold_jump"),
            "threshold_jump_suspicious": decision.get("threshold_jump_suspicious"),
            "n_estimators_best_iter_clf": decision.get("n_estimators_best_iter_clf"),
            "n_estimators_best_iter_reg": decision.get("n_estimators_best_iter_reg"),
            "train_val_cv_gap": decision.get("train_val_cv_gap"),
            "cv_mean": decision.get("cv_mean"),
            "cv_std": decision.get("cv_std"),
            "cv_scorer": decision.get("cv_scorer"),
            "balanced_accuracy": decision.get("balanced_accuracy"),
            "mcc": decision.get("mcc"),
            "precision_up": decision.get("precision_up"),
            "recall_up": decision.get("recall_up"),
            "precision_down": decision.get("precision_down"),
            "recall_down": decision.get("recall_down"),
            "train_up_ratio": decision.get("train_up_ratio"),
            "val_up_ratio": decision.get("val_up_ratio"),
            "test_up_ratio": decision.get("test_up_ratio"),
            "val_majority_baseline_acc": decision.get("val_majority_baseline_acc"),
            "test_majority_baseline_acc": decision.get("test_majority_baseline_acc"),
            "eval_majority_baseline_acc": decision.get("eval_majority_baseline_acc"),
            "max_eval_majority_baseline": decision.get("max_eval_majority_baseline"),
            "eval_split_healthy": decision.get("eval_split_healthy"),
            "eval_split_issue": decision.get("eval_split_issue"),
            "rmse_val": decision.get("rmse_val"),
            "error": decision.get("error"),
        })

    payload = {
        "generated_at": dt.datetime.now().isoformat(),
        "policy": PROMOTION_POLICY,
        "baseline_margin_required": PROMOTION_BASELINE_MARGIN,
        "max_val_test_gap": PROMOTION_MAX_VAL_TEST_GAP,
        "max_eval_majority_baseline": PROMOTION_MAX_EVAL_MAJORITY_BASELINE,
        "summary": summary,
        "decisions": report_rows,
    }

    with open(json_path, "w") as f:
        json.dump(payload, f, indent=2)
    with open(latest_json_path, "w") as f:
        json.dump(payload, f, indent=2)

    pd.DataFrame(report_rows).to_csv(csv_path, index=False)
    pd.DataFrame(report_rows).to_csv(latest_csv_path, index=False)

    logger.info(
        "[REPORT] XGBoost promotion summary | promoted=%s rejected=%s skipped=%s failed=%s",
        summary["promoted"],
        summary["rejected"],
        summary["skipped"],
        summary["failed"],
    )
    logger.info("[REPORT] Promotion JSON → %s", json_path)
    logger.info("[REPORT] Promotion CSV → %s", csv_path)

    return {
        "json_path": str(json_path),
        "csv_path": str(csv_path),
        "latest_json_path": str(latest_json_path),
        "latest_csv_path": str(latest_csv_path),
        "summary": summary,
    }


def _threshold_for_horizon(horizon: int) -> float:
    return float(THRESHOLDS.get(f"{horizon}d", THRESHOLDS["1d"]))


def _resolve_current_serving_version(entry: Dict[str, Any]) -> int | None:
    if not entry:
        return None
    status = entry.get("status", "ready")
    if status == "quarantined":
        return None  # quarantined entries are not a valid baseline
    if status == "ready":
        return entry.get("version")
    return entry.get("last_good_version")


def _resolve_current_serving_metrics(entry: Dict[str, Any]) -> Dict[str, Any]:
    if not entry:
        return {}
    if entry.get("status", "ready") == "ready":
        return entry.get("metrics", {}) or {}
    return entry.get("accepted_metrics", {}) or {}


def _build_promotion_decision(
    *,
    symbol: str,
    horizon: int,
    candidate_version: int,
    candidate_metrics: Dict[str, Any],
    existing_entry: Dict[str, Any],
) -> Dict[str, Any]:
    threshold = _threshold_for_horizon(horizon)
    previous_version = _resolve_current_serving_version(existing_entry)
    previous_metrics = _resolve_current_serving_metrics(existing_entry)
    previous_dir_acc = previous_metrics.get("dir_acc_val")
    candidate_dir_acc = _safe_float(candidate_metrics.get("dir_acc_val"), 0.0)

    # Absolute floor: candidate must clear a minimum honest accuracy bar.
    # This is independent of the historical baseline so a quarantine sweep
    # cannot artificially inflate promotion chances.
    meets_threshold = (
        candidate_dir_acc >= threshold
        and candidate_dir_acc >= PROMOTION_ABSOLUTE_ACC_FLOOR
    )

    # beats_previous is True when:
    #  a) there is no previous non-quarantined serving version (fresh start), OR
    #  b) candidate outperforms the previous honest model.
    # Quarantined entries have _effective_version=None / last_good_version=None,
    # so _resolve_current_serving_version returns None → pass by default.
    beats_previous = True if previous_dir_acc is None else candidate_dir_acc > _safe_float(
        previous_dir_acc, -np.inf)

    fit_status = candidate_metrics.get("fit_status", "unknown")
    fit_healthy = fit_status == "healthy"

    baseline_values = [
        _safe_float(candidate_metrics.get("baseline_up_acc"), 0.0),
        _safe_float(candidate_metrics.get("baseline_down_acc"), 0.0),
        _safe_float(candidate_metrics.get("baseline_prevdir_acc"), 0.0),
    ]
    best_baseline_acc = max(baseline_values)
    baseline_margin = candidate_dir_acc - best_baseline_acc
    beats_baseline = baseline_margin >= PROMOTION_BASELINE_MARGIN

    val_test_gap = candidate_metrics.get("val_test_gap")
    absolute_val_test_gap = abs(_safe_float(val_test_gap, 999.0))
    stable_val_test = absolute_val_test_gap <= PROMOTION_MAX_VAL_TEST_GAP
    eval_split_healthy = bool(candidate_metrics.get("eval_split_healthy", True))

    # Walk-forward gate: wf_gate_pass=True required when walk-forward was run.
    # wf_gate_pass=None means the gate was disabled (e.g. smoke runs) — passes.
    wf_result = candidate_metrics.get("walkforward", {}) or {}
    wf_gate_pass_raw = wf_result.get("wf_gate_pass")
    walkforward_pass = wf_gate_pass_raw is not False   # True or None → passes

    promoted = (
        meets_threshold
        and beats_previous
        and fit_healthy
        and beats_baseline
        and stable_val_test
        and eval_split_healthy
        and walkforward_pass
    )

    # Non-blocking sanity flag: if Youden's J on a thin val slice picked an
    # operating point that materially shifts test accuracy from the 0.5
    # baseline, surface it so reviewers can inspect.
    test_acc_at_05 = candidate_metrics.get("test_acc_at_0.5")
    threshold_jump = None
    threshold_jump_suspicious = False
    if test_acc_at_05 is not None:
        threshold_jump = abs(candidate_dir_acc - _safe_float(test_acc_at_05, candidate_dir_acc))
        threshold_jump_suspicious = threshold_jump > THRESHOLD_JUMP_SUSPICIOUS_DELTA

    return {
        "symbol": symbol,
        "horizon": horizon,
        "candidate_version": candidate_version,
        "previous_version": previous_version,
        "threshold": threshold,
        "candidate_dir_acc": candidate_dir_acc,
        "previous_dir_acc": previous_dir_acc,
        "meets_threshold": meets_threshold,
        "beats_previous": beats_previous,
        "fit_healthy": fit_healthy,
        "fit_status": fit_status,
        "beats_baseline": beats_baseline,
        "best_baseline_acc": round(best_baseline_acc, 4),
        "baseline_margin": round(baseline_margin, 4),
        "stable_val_test": stable_val_test,
        "max_val_test_gap": PROMOTION_MAX_VAL_TEST_GAP,
        "absolute_val_test_gap": round(absolute_val_test_gap, 4),
        "eval_split_healthy": eval_split_healthy,
        "eval_split_issue": candidate_metrics.get("eval_split_issue"),
        "eval_majority_baseline_acc": candidate_metrics.get("eval_majority_baseline_acc"),
        "max_eval_majority_baseline": PROMOTION_MAX_EVAL_MAJORITY_BASELINE,
        "decision_threshold_used": candidate_metrics.get("decision_threshold_used"),
        "decision_threshold_reason": candidate_metrics.get("decision_threshold_reason"),
        "test_acc_at_0.5": _safe_float(test_acc_at_05, None) if test_acc_at_05 is not None else None,
        "threshold_jump": round(threshold_jump, 4) if threshold_jump is not None else None,
        "threshold_jump_suspicious": threshold_jump_suspicious,
        "walkforward_pass": walkforward_pass,
        "wf_gate_pass": wf_gate_pass_raw,
        "wf_gate_reason": wf_result.get("wf_gate_reason"),
        "wf_dir_acc_median": wf_result.get("wf_dir_acc_median"),
        "wf_dir_acc_iqr": wf_result.get("wf_dir_acc_iqr"),
        "promoted": promoted,
        "policy": PROMOTION_POLICY,
    }


def _resolve_feature_path(features_dir: str, symbol: str) -> str:
    candidates = [
        os.path.join(features_dir, f"{symbol}_with_sentiment.parquet"),
        os.path.join(features_dir, f"{symbol}_features.parquet"),
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    raise FileNotFoundError(
        f"No features found for {symbol} in {features_dir}")


def time_based_split(
    df: pd.DataFrame,
    date_col: str = "Date",
    train_frac: float = 0.8,
    embargo_days: int = 0,
):
    df.columns = [col.strip() for col in df.columns]
    if date_col not in df.columns:
        candidates = [col for col in df.columns if col.lower() ==
                      date_col.lower()]
        if candidates:
            date_col = candidates[0]
        else:
            raise KeyError(
                f"Date column '{date_col}' not found in DataFrame columns: {df.columns.tolist()}")
    df = df.sort_values(date_col).reset_index(drop=True)
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    df = df.dropna(subset=[date_col]).reset_index(drop=True)
    df = df.astype(
        {col: 'float64' for col in df.select_dtypes(include='int').columns})
    n_splits = max(int(round(1 / max(1 - train_frac, 0.01))), 2)
    splits = list(
        purged_cv_splits(
            df[date_col].values,
            n_splits=n_splits,
            embargo_days=embargo_days,
        )
    )
    if not splits:
        raise RuntimeError(
            f"No valid purged split found for train_frac={train_frac} embargo_days={embargo_days}"
        )
    train_idx, test_idx = splits[-1]
    train = df.iloc[train_idx].copy()
    test = df.iloc[test_idx].copy()
    if len(test) > 0 and train[date_col].max() >= test[date_col].min():
        raise RuntimeError(
            f"Time overlap: train.max={train[date_col].max()} ≥ test.min={test[date_col].min()}"
        )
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


def batch_train_xgb(dataset_version=None):
    """
    Clean batch trainer using ONLY specialized trainer.
    """

    cfg = load_stocks_config()
    features_dir = os.path.join(cfg["output_dir"], "features")

    # Integrity gate (runs FIRST, before any training): never train on stale or
    # contaminated sector features. Hard-stops if the sector index parquets are
    # contaminated (duplicate series from an upstream yfinance defect); otherwise
    # rebuilds sector features if they disagree with the index parquets. Cannot be
    # bypassed by calling the trainer directly. See build_sector_features.
    from stocks.features.build_sector_features import ensure_sector_features_fresh
    ensure_sector_features_fresh(cfg, logger=logger)

    # 🔑 Load symbols from best_models.json if present
    best_models = _load_best_models()
    if best_models:
        symbols = list(best_models.keys())
        logger.info(
            f"✅ Using best_models.json → limiting training to {symbols}")
    else:
        symbols = get_training_symbols(cfg)
        logger.info(
            f"⚠️ No best_models.json found → training all from config: {symbols}")

    all_passed = True
    promotion_decisions: list[Dict[str, Any]] = []

    for symbol in symbols:
        try:
            # Ensure features exist
            patterns = [f"{symbol}_with_sentiment", f"{symbol}_features"]
            candidates = [
                fn for fn in os.listdir(features_dir)
                if any(fn.startswith(p) for p in patterns)
            ]

            if not candidates:
                logger.warning(f"No features found for {symbol}, skipping.")
                promotion_decisions.append({
                    "symbol": symbol,
                    "horizon": None,
                    "candidate_version": None,
                    "previous_version": None,
                    "candidate_dir_acc": None,
                    "previous_dir_acc": None,
                    "threshold": None,
                    "meets_threshold": None,
                    "beats_previous": None,
                    "promoted": False,
                    "outcome": "skipped",
                    "reason": "missing_features",
                    "policy": PROMOTION_POLICY,
                    "status": "skipped",
                    "rmse_val": None,
                    "error": None,
                })
                continue

            candidates.sort()
            logger.info(f"Using features for {symbol}: {candidates[-1]}")

            # 🔥 NEW: Call specialized trainer
            decisions = train_specialized_xgb(symbol=symbol, cfg=cfg,
                                              dataset_version=dataset_version)
            promotion_decisions.extend(decisions)

        except Exception as e:
            logger.error(f"[TRAIN] Failed for {symbol}: {e}")
            promotion_decisions.append({
                "symbol": symbol,
                "horizon": None,
                "candidate_version": None,
                "previous_version": None,
                "candidate_dir_acc": None,
                "previous_dir_acc": None,
                "threshold": None,
                "meets_threshold": None,
                "beats_previous": None,
                "promoted": False,
                "outcome": "failed",
                "reason": "symbol_training_failed",
                "policy": PROMOTION_POLICY,
                "status": "failed",
                "rmse_val": None,
                "error": str(e),
            })
            all_passed = False

    report_info = _write_batch_promotion_report(cfg, promotion_decisions)

    # 🔑 Registry update (batch-level versioning)
    registry_file = "model_registry.json"

    if all_passed:
        try:
            if os.path.exists(registry_file):
                with open(registry_file) as f:
                    reg = json.load(f)
            else:
                reg = {}

            reg["xgboost_batch"] = {
                "version": reg.get("xgboost_batch", {}).get("version", 0) + 1,
                "last_retrain": dt.datetime.now().isoformat(),
                "reason": "specialized_batch_retrain",
                "promotion_policy": PROMOTION_POLICY,
                "promotion_report_json": report_info["json_path"],
                "promotion_report_csv": report_info["csv_path"],
                "promotion_summary": report_info["summary"],
            }

            with open(registry_file, "w") as f:
                json.dump(reg, f, indent=2)

            logger.info("✅ Updated batch registry for xgboost.")

        except Exception as e:
            logger.error(f"Failed to update registry: {e}")
    else:
        logger.warning(
            "⚠️ Some symbols failed → batch registry not updated."
        )


def train_specialized_xgb(*, symbol: str, cfg: dict, dataset_version=None):
    """
    Production-safe trainer for specialized XGBoost models.

    - Uses time-based split for validation
    - Avoids overfitting
    - Re-trains on full dataset after validation
    - Saves versioned artifacts
    """

    logger.info(f"[TRAIN] Starting specialized training for {symbol}")
    promotion_decisions: list[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Load features
    # ------------------------------------------------------------------
    features_dir = os.path.join(cfg["output_dir"], "features")
    features_path = _resolve_feature_path(features_dir, symbol)

    if not os.path.exists(features_path):
        raise FileNotFoundError(f"No features found for {symbol}")

    df = pd.read_parquet(features_path)

    price_col = cfg["price_column"]
    date_col = cfg["date_column"]
    dir_col = cfg["direction_column"]
    horizons = cfg["multi_horizon"]

    df = strip_target_like_columns(df, horizons, extra_columns=[dir_col])

    df = df.sort_values(date_col).reset_index(drop=True)
    target_health = _target_health_for_symbol(cfg, symbol)

    # Keep only numeric feature columns
    X_base = df.drop(
        columns=[price_col, date_col, cfg.get(
            "ticker_column", "Ticker"), "ticker"],
        errors="ignore"
    ).select_dtypes(include=["number"])
    X_base = strip_target_like_columns(
        X_base, horizons, extra_columns=[dir_col])
    check_no_future_features(X_base.columns, horizons)

    models_dir = os.path.join(cfg["output_dir"], "models")
    os.makedirs(models_dir, exist_ok=True)

    for h in horizons:
        logger.info(f"[TRAIN] {symbol} → t+{h}")
        horizon_health = target_health.get(str(h), target_health.get(h, {}))
        if horizon_health.get("status") == "skip":
            reason = horizon_health.get("reason", "target_hygiene_skip")
            logger.warning(
                "[TRAIN] Skipping %s t+%s due to target hygiene: %s",
                symbol,
                h,
                reason,
            )
            promotion_decisions.append(
                _skipped_promotion_decision(
                    symbol=symbol,
                    horizon=h,
                    reason=reason,
                )
            )
            continue

        # Create targets
        df[f"target_price_t+{h}"] = df[price_col].shift(-h)
        df[f"target_dir_t+{h}"] = (
            df[f"target_price_t+{h}"] > df[price_col]
        ).astype(int)

        valid = df[f"target_price_t+{h}"].notna()
        df_valid = df.loc[valid].copy()

        if len(df_valid) < 100:
            logger.warning(
                f"[TRAIN] Not enough rows for {symbol} t+{h}: {len(df_valid)}")
            promotion_decisions.append({
                "symbol": symbol,
                "horizon": h,
                "candidate_version": None,
                "previous_version": _resolve_current_serving_version(load_registry().get(f"{symbol}_xgb_t+{h}_specialized", {})),
                "candidate_dir_acc": None,
                "previous_dir_acc": None,
                "threshold": _threshold_for_horizon(h),
                "meets_threshold": False,
                "beats_previous": False,
                "promoted": False,
                "outcome": "skipped",
                "reason": "insufficient_rows",
                "policy": PROMOTION_POLICY,
                "status": "skipped",
                "up_ratio": None,
                "n_test_samples": None,
                "baseline_up_acc": None,
                "baseline_down_acc": None,
                "baseline_prevdir_acc": None,
                "shuffle_acc": None,
                "tp": None,
                "tn": None,
                "fp": None,
                "fn": None,
                "train_acc": None,
                "val_acc": None,
                "train_val_gap": None,
                "val_test_gap": None,
                "fit_status": None,
                "fit_reason": None,
                "rmse_val": None,
                "error": None,
            })
            continue

        try:
            # ================================================================
            # HYPERPARAMETER TUNING & FEATURE SELECTION (70/15/15 SPLIT)
            # ================================================================

            # Train classifier with hyperparameter tuning
            clf_result = train_with_hyperparameter_tuning(
                df=df_valid,
                horizon=h,
                price_col=price_col,
                date_col=date_col,
                target_col=f"target_dir_t+{h}",
                X_features=X_base,
                model_type="classifier",
                cfg=cfg,
            )

            clf = clf_result["model"]
            selected_features_clf = clf_result["selected_features"]
            dir_acc = clf_result["test_metric"]  # Test set accuracy

            # Diagnostics for the classifier test set
            test_labels = clf_result.get("test_labels")
            test_pred = np.asarray(clf_result.get("test_pred"))
            test_pred_proba = clf_result.get("test_pred_proba")
            if test_pred_proba is None:
                test_pred_proba = test_pred

            label_stats = compute_label_stats(test_labels)
            baseline_scores = baselines(test_labels)
            conf = confusion(test_labels, test_pred)
            class_metrics = classification_metrics(test_labels, test_pred)
            split_diagnostics = split_label_diagnostics(
                train=np.asarray(clf_result.get("train_labels")),
                validation=np.asarray(clf_result.get("val_labels")),
                test=np.asarray(test_labels),
                max_eval_majority_baseline=PROMOTION_MAX_EVAL_MAJORITY_BASELINE,
            )
            shuffle_acc = shuffle_check(test_labels, test_pred_proba)

            # Train regressor with hyperparameter tuning
            reg_result = train_with_hyperparameter_tuning(
                df=df_valid,
                horizon=h,
                price_col=price_col,
                date_col=date_col,
                target_col=f"target_price_t+{h}",
                X_features=X_base,
                model_type="regressor",
                cfg=cfg,
            )

            reg = reg_result["model"]
            selected_features_reg = reg_result["selected_features"]
            rmse = reg_result["test_metric"]  # Test set RMSE

            # Use union of selected features from both models
            selected_features = list(
                set(selected_features_clf + selected_features_reg))
            selected_features = [
                f for f in X_base.columns if f in selected_features]

            logger.info(
                f"[TRAIN] {symbol} t+{h} | Features: {len(X_base.columns)} → {len(selected_features)} "
                f"({100*len(selected_features)/len(X_base.columns):.1f}%) | "
                f"dir_acc={dir_acc:.3f} | rmse={rmse:.2f}"
            )

            check_accuracy_sanity(float(dir_acc), threshold=0.95,
                                  context=f"symbol={symbol} horizon={h}")

            # ================================================================
            # VERSIONING & PROMOTION
            # ================================================================
            registry = load_registry()
            key = f"{symbol}_xgb_t+{h}_specialized"
            existing_entry = registry.get(key, {})
            prev_version = existing_entry.get("version", 0)
            version = prev_version + 1

            # Decision threshold and tuning diagnostics from the classifier path
            decision_threshold_used = clf_result.get("decision_threshold", 0.5)
            decision_threshold_method = clf_result.get("decision_threshold_method", "fixed")
            decision_threshold_reason = clf_result.get("decision_threshold_reason", "fixed")
            val_class_counts = clf_result.get("val_class_counts") or {}
            test_acc_at_05 = clf_result.get("test_acc_at_0.5")

            candidate_metrics = {
                # `dir_acc_val` is preserved verbatim for registry backward
                # compatibility; after this PR it holds test accuracy at the
                # *tuned* threshold. New consumers should prefer `dir_acc_test`.
                "dir_acc_val": round(float(dir_acc), 4),
                "dir_acc_test": round(float(dir_acc), 4),
                "dir_acc_threshold_used": round(float(decision_threshold_used), 4),
                "metric_split": "test",
                "rmse_val": round(float(rmse), 4),
                "n_features_original": len(X_base.columns),
                "n_features_selected": len(selected_features),
                "selected_features": selected_features,
                "up_ratio": round(float(label_stats["up_ratio"]), 4),
                "n_test_samples": int(label_stats["n_test"]),
                "baseline_up_acc": round(float(baseline_scores["baseline_up_acc"]), 4),
                "baseline_down_acc": round(float(baseline_scores["baseline_down_acc"]), 4),
                "baseline_prevdir_acc": round(float(baseline_scores["baseline_prevdir_acc"]), 4),
                "shuffle_acc": round(float(shuffle_acc), 4),
                "tp": int(conf["tp"]),
                "tn": int(conf["tn"]),
                "fp": int(conf["fp"]),
                "fn": int(conf["fn"]),
                "balanced_accuracy": class_metrics["balanced_accuracy"],
                "mcc": class_metrics["mcc"],
                "precision_up": class_metrics["precision_up"],
                "recall_up": class_metrics["recall_up"],
                "precision_down": class_metrics["precision_down"],
                "recall_down": class_metrics["recall_down"],
                "train_up_ratio": round(float(split_diagnostics["train"]["up_ratio"]), 4),
                "val_up_ratio": round(float(split_diagnostics["validation"]["up_ratio"]), 4),
                "test_up_ratio": round(float(split_diagnostics["test"]["up_ratio"]), 4),
                "val_majority_baseline_acc": round(float(split_diagnostics["validation"]["majority_acc"]), 4),
                "test_majority_baseline_acc": round(float(split_diagnostics["test"]["majority_acc"]), 4),
                "eval_majority_baseline_acc": split_diagnostics["eval_majority_baseline_acc"],
                "max_eval_majority_baseline": split_diagnostics["max_eval_majority_baseline"],
                "eval_split_healthy": split_diagnostics["eval_split_healthy"],
                "eval_split_issue": split_diagnostics["eval_split_issue"],
                "train_acc": round(float(clf_result.get("train_metric", 0.0)), 4),
                "val_acc": round(float(clf_result.get("val_metric", 0.0)), 4),
                "train_val_gap": round(float(clf_result.get("train_val_gap", 0.0)), 4),
                "val_test_gap": round(float(clf_result.get("val_test_gap", 0.0)), 4),
                "train_val_cv_gap": (
                    round(float(clf_result["train_val_cv_gap"]), 4)
                    if clf_result.get("train_val_cv_gap") is not None else None
                ),
                "cv_mean": (
                    round(float(clf_result["cv_mean"]), 4)
                    if clf_result.get("cv_mean") is not None else None
                ),
                "cv_std": (
                    round(float(clf_result["cv_std"]), 4)
                    if clf_result.get("cv_std") is not None else None
                ),
                "cv_scorer": clf_result.get("cv_scorer"),
                "fit_status": clf_result.get("fit_status", "unknown"),
                "fit_reason": clf_result.get("fit_reason", ""),
                # Codex Round-4: separate clf_/reg_ fit fields so regressor
                # health is observable. Legacy `fit_status` above stays mapped
                # to the classifier (governance is classifier-only).
                "clf_fit_status": clf_result.get("fit_status", "unknown"),
                "clf_fit_reason": clf_result.get("fit_reason", ""),
                "reg_fit_status": reg_result.get("fit_status", "unknown"),
                "reg_fit_reason": reg_result.get("fit_reason", ""),
                "reg_train_rmse": (
                    round(float(reg_result["train_rmse"]), 6)
                    if reg_result.get("train_rmse") is not None else None
                ),
                "reg_val_rmse": (
                    round(float(reg_result["val_rmse"]), 6)
                    if reg_result.get("val_rmse") is not None else None
                ),
                "reg_test_rmse": (
                    round(float(reg_result["test_rmse"]), 6)
                    if reg_result.get("test_rmse") is not None else None
                ),
                "scale_pos_weight": round(float(clf_result.get("scale_pos_weight") or 1.0), 4),
                "decision_threshold": round(float(decision_threshold_used), 4),
                "decision_threshold_method": decision_threshold_method,
                "decision_threshold_reason": decision_threshold_reason,
                "decision_threshold_used": round(float(decision_threshold_used), 4),
                "val_class_counts": val_class_counts,
                "test_acc_at_0.5": (
                    round(float(test_acc_at_05), 4) if test_acc_at_05 is not None else None
                ),
                "n_estimators_best_iter_clf": clf_result.get("n_estimators_best_iter"),
                "n_estimators_best_iter_reg": reg_result.get("n_estimators_best_iter"),
            }

            if candidate_metrics["fit_status"] != "healthy":
                logger.warning(
                    "[FIT] %s t+%s fit_status=%s | reason=%s | train_acc=%.4f val_acc=%.4f test_acc=%.4f "
                    "| balanced_acc=%s eval_majority_baseline=%.4f",
                    symbol,
                    h,
                    candidate_metrics["fit_status"],
                    candidate_metrics["fit_reason"],
                    candidate_metrics["train_acc"],
                    candidate_metrics["val_acc"],
                    candidate_metrics["dir_acc_val"],
                    candidate_metrics["balanced_accuracy"],
                    candidate_metrics["eval_majority_baseline_acc"],
                )

            promotion = _build_promotion_decision(
                symbol=symbol,
                horizon=h,
                candidate_version=version,
                candidate_metrics=candidate_metrics,
                existing_entry=existing_entry,
            )

            # Save models with selected features metadata.
            # `decision_threshold` is surfaced at the top level of the
            # classifier bundle (alongside `model` and `features_selected`)
            # so the predictor can read it without going through `metrics`.
            joblib.dump(
                {
                    "model": clf,
                    "features_original": list(X_base.columns),
                    "features_selected": selected_features_clf,
                    "version": version,
                    "metrics": candidate_metrics,
                    "promotion": promotion,
                    "tuning_params": clf_result.get("best_hyperparams", {}),
                    "feature_importance": clf_result.get("feature_importance", [])[:20],
                    "decision_threshold": decision_threshold_used,
                    "decision_threshold_method": decision_threshold_method,
                    "decision_threshold_reason": decision_threshold_reason,
                    "val_class_counts": val_class_counts,
                    "n_estimators_best_iter": clf_result.get("n_estimators_best_iter"),
                },
                os.path.join(
                    models_dir, f"xgb_direction_t+{h}_{symbol}_v{version}.joblib")
            )

            joblib.dump(
                {
                    "model": reg,
                    "features_original": list(X_base.columns),
                    "features_selected": selected_features_reg,
                    "version": version,
                    "metrics": candidate_metrics,
                    "promotion": promotion,
                    "tuning_params": reg_result.get("best_hyperparams", {}),
                    "feature_importance": reg_result.get("feature_importance", [])[:20],
                    "n_estimators_best_iter": reg_result.get("n_estimators_best_iter"),
                },
                os.path.join(
                    models_dir, f"xgb_close_t+{h}_{symbol}_v{version}.joblib")
            )

            promoted = promotion["promoted"]
            status = "ready" if promoted else "candidate"
            last_good_version = version if promoted else promotion["previous_version"]
            accepted_metrics = candidate_metrics if promoted else _resolve_current_serving_metrics(
                existing_entry)
            outcome = "promoted" if promoted else "rejected"
            reason = _promotion_reason(promotion)

            register_model(
                model_name="xgb",
                symbol=symbol,
                horizon=h,
                mode="specialized",
                version=version,
                status=status,
                last_good_version=last_good_version,
                price_column=price_col,
                dataset_version=dataset_version,
                metrics=candidate_metrics,
                extra_fields={
                    "accepted_metrics": accepted_metrics,
                    "promotion_policy": promotion["policy"],
                    "promotion": promotion,
                    "selected_features": selected_features,
                    "feature_reduction_pct": round(100 * (1 - len(selected_features) / len(X_base.columns)), 1),
                },
            )

            promotion_decisions.append({
                **promotion,
                "outcome": outcome,
                "reason": reason,
                "status": status,
                "up_ratio": candidate_metrics["up_ratio"],
                "n_test_samples": candidate_metrics["n_test_samples"],
                "baseline_up_acc": candidate_metrics["baseline_up_acc"],
                "baseline_down_acc": candidate_metrics["baseline_down_acc"],
                "baseline_prevdir_acc": candidate_metrics["baseline_prevdir_acc"],
                "shuffle_acc": candidate_metrics["shuffle_acc"],
                "tp": candidate_metrics["tp"],
                "tn": candidate_metrics["tn"],
                "fp": candidate_metrics["fp"],
                "fn": candidate_metrics["fn"],
                "balanced_accuracy": candidate_metrics.get("balanced_accuracy"),
                "mcc": candidate_metrics.get("mcc"),
                "precision_up": candidate_metrics.get("precision_up"),
                "recall_up": candidate_metrics.get("recall_up"),
                "precision_down": candidate_metrics.get("precision_down"),
                "recall_down": candidate_metrics.get("recall_down"),
                "train_up_ratio": candidate_metrics.get("train_up_ratio"),
                "val_up_ratio": candidate_metrics.get("val_up_ratio"),
                "test_up_ratio": candidate_metrics.get("test_up_ratio"),
                "val_majority_baseline_acc": candidate_metrics.get("val_majority_baseline_acc"),
                "test_majority_baseline_acc": candidate_metrics.get("test_majority_baseline_acc"),
                "eval_majority_baseline_acc": candidate_metrics.get("eval_majority_baseline_acc"),
                "max_eval_majority_baseline": candidate_metrics.get("max_eval_majority_baseline"),
                "eval_split_healthy": candidate_metrics.get("eval_split_healthy"),
                "eval_split_issue": candidate_metrics.get("eval_split_issue"),
                "train_acc": candidate_metrics.get("train_acc"),
                "val_acc": candidate_metrics.get("val_acc"),
                "train_val_gap": candidate_metrics.get("train_val_gap"),
                "val_test_gap": candidate_metrics.get("val_test_gap"),
                "fit_status": candidate_metrics.get("fit_status"),
                "fit_reason": candidate_metrics.get("fit_reason"),
                "clf_fit_status": candidate_metrics.get("clf_fit_status"),
                "clf_fit_reason": candidate_metrics.get("clf_fit_reason"),
                "reg_fit_status": candidate_metrics.get("reg_fit_status"),
                "reg_fit_reason": candidate_metrics.get("reg_fit_reason"),
                "reg_train_rmse": candidate_metrics.get("reg_train_rmse"),
                "reg_val_rmse": candidate_metrics.get("reg_val_rmse"),
                "reg_test_rmse": candidate_metrics.get("reg_test_rmse"),
                "dir_acc_test": candidate_metrics.get("dir_acc_test"),
                "dir_acc_threshold_used": candidate_metrics.get("dir_acc_threshold_used"),
                "metric_split": candidate_metrics.get("metric_split"),
                "decision_threshold": candidate_metrics.get("decision_threshold"),
                "decision_threshold_method": candidate_metrics.get("decision_threshold_method"),
                "decision_threshold_reason": candidate_metrics.get("decision_threshold_reason"),
                "val_class_counts": candidate_metrics.get("val_class_counts"),
                "test_acc_at_0.5": candidate_metrics.get("test_acc_at_0.5"),
                "n_estimators_best_iter_clf": candidate_metrics.get("n_estimators_best_iter_clf"),
                "n_estimators_best_iter_reg": candidate_metrics.get("n_estimators_best_iter_reg"),
                "train_val_cv_gap": candidate_metrics.get("train_val_cv_gap"),
                "cv_mean": candidate_metrics.get("cv_mean"),
                "cv_std": candidate_metrics.get("cv_std"),
                "cv_scorer": candidate_metrics.get("cv_scorer"),
                "scale_pos_weight": candidate_metrics.get("scale_pos_weight"),
                "rmse_val": candidate_metrics["rmse_val"],
                "error": None,
            })

            if promoted:
                logger.info(
                    "[PROMOTION] %s t+%s v%s PROMOTED ✓ | dir_acc=%.4f (threshold %.4f) | "
                    "features %d→%d (%.1f%% reduction)",
                    symbol, h, version,
                    promotion["candidate_dir_acc"],
                    promotion["threshold"],
                    len(X_base.columns),
                    len(selected_features),
                    100 * (1 - len(selected_features) / len(X_base.columns))
                )
            else:
                logger.info(
                    "[PROMOTION] %s t+%s v%s REJECTED ✗ | dir_acc=%.4f (threshold %.4f) | "
                    "features %d→%d (%.1f%% reduction)",
                    symbol, h, version,
                    promotion["candidate_dir_acc"],
                    promotion["threshold"],
                    len(X_base.columns),
                    len(selected_features),
                    100 * (1 - len(selected_features) / len(X_base.columns))
                )

            logger.info(f"[TRAIN] ✅ Saved v{version} for {symbol} t+{h}")

        except Exception as e:
            logger.error(
                f"[TRAIN] Failed to train {symbol} t+{h}: {e}", exc_info=True)
            promotion_decisions.append({
                "symbol": symbol,
                "horizon": h,
                "candidate_version": None,
                "previous_version": _resolve_current_serving_version(load_registry().get(f"{symbol}_xgb_t+{h}_specialized", {})),
                "candidate_dir_acc": None,
                "previous_dir_acc": None,
                "threshold": _threshold_for_horizon(h),
                "meets_threshold": False,
                "beats_previous": False,
                "promoted": False,
                "outcome": "failed",
                "reason": str(e),
                "policy": PROMOTION_POLICY,
                "status": "failed",
                "up_ratio": None,
                "n_test_samples": None,
                "baseline_up_acc": None,
                "baseline_down_acc": None,
                "baseline_prevdir_acc": None,
                "shuffle_acc": None,
                "tp": None,
                "tn": None,
                "fp": None,
                "fn": None,
                "train_acc": None,
                "val_acc": None,
                "train_val_gap": None,
                "val_test_gap": None,
                "fit_status": None,
                "fit_reason": None,
                "rmse_val": None,
                "error": str(e),
            })

    logger.info(f"[TRAIN] 🚀 Completed training for {symbol}")
    return promotion_decisions
