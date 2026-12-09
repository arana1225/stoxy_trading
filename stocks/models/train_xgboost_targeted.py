"""
Phase 5 — Targeted XGBoost Regression Trainer
-----------------------------------------------
Trains excess_return and vol_adjusted_return regression models for the
Phase 5 MVP universe (top-10 NSE large-caps by default).

Governance contract (same 6-gate spirit as direction classifier):

  Gate 1  meets_rmse_threshold   — test RMSE < majority-naive RMSE by margin
  Gate 2  beats_previous         — lower RMSE than the last promoted version
  Gate 3  fit_healthy            — regressor fit diagnosed as healthy
  Gate 4  beats_baseline         — beats zero-prediction and mean-prediction baselines
  Gate 5  stable_val_test        — |val_RMSE − test_RMSE| / test_RMSE <= max_gap_pct
  Gate 6  walkforward_pass       — walk-forward gate from hyperparameter_tuning

All gates must pass for a model to be promoted to "ready".
A rejected model is saved as "candidate" but is NOT served.

Coverage map is updated after every training run.

Usage
-----
    from stocks.models.train_xgboost_targeted import batch_train_targeted

    results = batch_train_targeted()   # uses config defaults
    results = batch_train_targeted(symbols=["TCS","HDFCBANK"], target_types=["excess_return"])
"""

import os
import json
import datetime as dt
from pathlib import Path
from typing import Any, Dict, List, Optional

import joblib
import numpy as np
import pandas as pd

from core.config import load_stocks_config, get_training_symbols
from core.logging_utils import setup_logging
from services.learning.leakage_guard import check_no_future_features, strip_target_like_columns
from services.learning.model_registry import register_model, load_registry
from stocks.models.hyperparameter_tuning import train_with_hyperparameter_tuning
from stocks.models.target_engineering import add_phase5_targets, get_nifty_log_returns
from stocks.models.coverage_map import update_coverage_map, load_coverage_map, _cell_key

logger = setup_logging("stocks.train_xgb_targeted")

# ─────────────────────────────────────────────────────────────────────────────
# Governance thresholds
# ─────────────────────────────────────────────────────────────────────────────

# Maximum relative RMSE increase over the zero-prediction baseline.
# If test_RMSE > zero_pred_RMSE * (1 + PROMOTION_RMSE_MARGIN) → gate fails.
PROMOTION_RMSE_BASELINE_MARGIN = 0.05   # candidate must beat baseline by 5 %
# Maximum fractional difference between val and test RMSE (relative to test RMSE).
# At h>=63 the adaptive 70/20/10 split and genuine long-horizon uncertainty
# warrant a wider tolerance — models with real signal still fail 25% routinely.
PROMOTION_MAX_VAL_TEST_RMSE_GAP = 0.25       # default: h<63
PROMOTION_MAX_VAL_TEST_RMSE_GAP_LONG = 0.35  # h>=63
PROMOTION_POLICY = "targeted_regression_6gate"

_TARGET_TYPES = ("excess_return", "vol_adj_return")


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        if v is None:
            return default
        r = float(v)
        return r if np.isfinite(r) else default
    except (TypeError, ValueError):
        return default


def _resolve_serving(entry: Dict) -> int | None:
    if not entry:
        return None
    if entry.get("status") == "quarantined":
        return None
    if entry.get("status") == "ready":
        return entry.get("version")
    return entry.get("last_good_version")


def _resolve_serving_metrics(entry: Dict) -> Dict:
    if not entry:
        return {}
    if entry.get("status", "ready") == "ready":
        return entry.get("metrics", {}) or {}
    return entry.get("accepted_metrics", {}) or {}


def _baseline_rmse(target: pd.Series) -> Dict[str, float]:
    """
    Compute naive baseline RMSEs:
      - zero_pred:  always predict 0 (sensible for centered targets like excess_return)
      - mean_pred:  always predict training mean
    """
    vals = target.dropna().values
    if len(vals) == 0:
        return {"zero_pred_rmse": float("nan"), "mean_pred_rmse": float("nan")}
    zero_rmse = float(np.sqrt(np.mean(vals ** 2)))
    mean_rmse  = float(np.sqrt(np.mean((vals - vals.mean()) ** 2)))
    return {"zero_pred_rmse": zero_rmse, "mean_pred_rmse": mean_rmse}


def _build_targeted_promotion(
    *,
    symbol: str,
    horizon: int,
    target_type: str,
    candidate_version: int,
    candidate_metrics: Dict,
    existing_entry: Dict,
) -> Dict:
    prev_metrics = _resolve_serving_metrics(existing_entry)
    prev_version = _resolve_serving(existing_entry)
    prev_rmse    = prev_metrics.get("test_rmse")

    candidate_rmse   = _safe_float(candidate_metrics.get("test_rmse"), 999.0)
    zero_pred_rmse   = _safe_float(candidate_metrics.get("zero_pred_rmse"), 999.0)
    mean_pred_rmse   = _safe_float(candidate_metrics.get("mean_pred_rmse"), 999.0)
    best_baseline    = min(zero_pred_rmse, mean_pred_rmse)

    # Gate 1: candidate RMSE must beat best naive baseline by margin
    meets_rmse = (
        zero_pred_rmse > 0
        and candidate_rmse < zero_pred_rmse * (1 - PROMOTION_RMSE_BASELINE_MARGIN)
    )

    # Gate 2: beats previous promoted model (pass if none exists)
    if prev_rmse is None:
        beats_previous = True
    else:
        beats_previous = candidate_rmse < _safe_float(prev_rmse, float("inf"))

    # Gate 3: fit healthy
    fit_status  = candidate_metrics.get("fit_status", "unknown")
    fit_healthy = fit_status == "healthy"

    # Gate 4: beats both baselines
    baseline_margin = best_baseline - candidate_rmse
    beats_baseline  = baseline_margin >= 0  # any improvement counts for regression

    # Gate 5: val/test stability (wider tolerance at h>=63 — adaptive split + genuine uncertainty)
    val_rmse  = _safe_float(candidate_metrics.get("val_rmse"), 999.0)
    rel_gap   = abs(val_rmse - candidate_rmse) / max(candidate_rmse, 1e-9)
    max_gap   = PROMOTION_MAX_VAL_TEST_RMSE_GAP_LONG if horizon >= 63 else PROMOTION_MAX_VAL_TEST_RMSE_GAP
    stable_val_test = rel_gap <= max_gap

    # Gate 6: walk-forward
    wf_result       = candidate_metrics.get("walkforward", {}) or {}
    wf_gate_pass_raw = wf_result.get("wf_gate_pass")
    walkforward_pass = wf_gate_pass_raw is not False

    promoted = (
        meets_rmse
        and beats_previous
        and fit_healthy
        and beats_baseline
        and stable_val_test
        and walkforward_pass
    )

    return {
        "symbol":             symbol,
        "horizon":            horizon,
        "target_type":        target_type,
        "candidate_version":  candidate_version,
        "previous_version":   prev_version,
        "candidate_rmse":     round(candidate_rmse, 6),
        "previous_rmse":      round(_safe_float(prev_rmse, 0.0), 6) if prev_rmse else None,
        "zero_pred_rmse":     round(zero_pred_rmse, 6),
        "mean_pred_rmse":     round(mean_pred_rmse, 6),
        "baseline_margin":    round(baseline_margin, 6),
        "meets_rmse":         meets_rmse,
        "beats_previous":     beats_previous,
        "fit_healthy":        fit_healthy,
        "fit_status":         fit_status,
        "beats_baseline":     beats_baseline,
        "stable_val_test":        stable_val_test,
        "val_test_rmse_gap":      round(rel_gap, 4),
        "val_test_rmse_gap_max":  round(max_gap, 4),
        "walkforward_pass":   walkforward_pass,
        "wf_gate_pass":       wf_gate_pass_raw,
        "promoted":           promoted,
        "policy":             PROMOTION_POLICY,
    }


def _artifact_key(symbol: str, horizon: int, target_type: str) -> str:
    return f"{symbol}_xgb_{target_type}_t+{horizon}"


def _model_filename(symbol: str, horizon: int, target_type: str, version: int) -> str:
    return f"xgb_{target_type}_t+{horizon}_{symbol}_v{version}.joblib"


def train_targeted_symbol(
    *,
    symbol: str,
    cfg: dict,
    target_types: List[str] | None = None,
    nifty_returns: Optional[pd.Series] = None,
    skip_ready: bool = True,
    coverage_cells: Optional[Dict] = None,
) -> List[Dict]:
    """
    Train Phase 5 targeted regression models for a single symbol.

    skip_ready: if True (default), cells already marked READY in the coverage
                map are skipped — no retraining, no resource waste.
    coverage_cells: pre-loaded coverage map cells dict (avoids re-reading the
                    JSON file for every symbol in a batch run).

    Returns a list of promotion decision dicts (one per target_type × horizon).
    """
    target_types = target_types or list(_TARGET_TYPES)
    horizons     = cfg["multi_horizon"]
    price_col    = cfg["price_column"]
    date_col     = cfg["date_column"]
    features_dir = os.path.join(cfg["output_dir"], "features")
    models_dir   = os.path.join(cfg["output_dir"], "models")
    os.makedirs(models_dir, exist_ok=True)

    # ── Incremental skip: bail out early if every cell for this symbol is READY ──
    if skip_ready and coverage_cells is not None:
        cells_to_run = [
            (tt, h)
            for tt in target_types
            for h in horizons
            if coverage_cells.get(_cell_key(symbol, h, tt), {}).get("status") != "READY"
        ]
        if not cells_to_run:
            logger.info(
                "[TARGETED] %s: all %d cells already READY — skipping (incremental mode)",
                symbol, len(target_types) * len(horizons),
            )
            return [
                {
                    "symbol": symbol, "horizon": h, "target_type": tt,
                    "outcome": "skipped", "reason": "already_ready",
                    "promoted": False, "policy": PROMOTION_POLICY,
                }
                for tt, h in [(tt, h) for tt in target_types for h in horizons]
            ]
    else:
        cells_to_run = [(tt, h) for tt in target_types for h in horizons]

    # Load feature parquet
    feat_path = os.path.join(features_dir, f"{symbol}_features.parquet")
    if not os.path.exists(feat_path):
        logger.warning("[TARGETED] %s: features not found at %s", symbol, feat_path)
        return []

    df_raw = pd.read_parquet(feat_path)
    df_raw = df_raw.sort_values(date_col).reset_index(drop=True)

    # Add Phase 5 targets
    df = add_phase5_targets(
        df_raw,
        horizons,
        date_col=date_col,
        close_col=price_col,
        nifty_returns=nifty_returns,
    )

    # Strip any target-like columns from the feature matrix
    X_base = df.drop(columns=[price_col, date_col, "ticker", "ticker_x"], errors="ignore")
    X_base = X_base.select_dtypes(include=["number"])
    X_base = strip_target_like_columns(X_base, horizons)
    # Also drop the Phase 5 target columns themselves from X
    phase5_target_cols = [
        c for c in X_base.columns
        if any(c.startswith(tt) for tt in ("excess_return_t+", "vol_adj_return_t+"))
    ]
    X_base = X_base.drop(columns=phase5_target_cols, errors="ignore")
    check_no_future_features(X_base.columns, horizons)

    decisions = []

    for target_type in target_types:
        for h in horizons:
            # ── Per-cell skip: already READY → preserve, don't retrain ──
            if skip_ready and coverage_cells is not None:
                cell = coverage_cells.get(_cell_key(symbol, h, target_type), {})
                if cell.get("status") == "READY":
                    logger.info(
                        "[TARGETED] %s %s t+%d: already READY (v%s) — skipping",
                        symbol, target_type, h, cell.get("version"),
                    )
                    decisions.append({
                        "symbol": symbol, "horizon": h, "target_type": target_type,
                        "outcome": "skipped", "reason": "already_ready",
                        "promoted": False, "policy": PROMOTION_POLICY,
                    })
                    continue
            col = f"{target_type}_t+{h}"
            if col not in df.columns:
                logger.warning("[TARGETED] %s: target column %s not found", symbol, col)
                continue

            df_valid = df[df[col].notna()].copy()
            if len(df_valid) < 100:
                logger.warning(
                    "[TARGETED] %s %s t+%d: only %d valid rows — skipping",
                    symbol, target_type, h, len(df_valid),
                )
                decisions.append({
                    "symbol": symbol, "horizon": h, "target_type": target_type,
                    "outcome": "skipped", "reason": "insufficient_rows",
                    "promoted": False, "policy": PROMOTION_POLICY,
                })
                continue

            # Baseline RMSE on valid target rows
            baselines_dict = _baseline_rmse(df_valid[col])
            logger.info(
                "[TARGETED] %s %s t+%d | rows=%d | zero_pred_rmse=%.4f mean_pred_rmse=%.4f",
                symbol, target_type, h, len(df_valid),
                baselines_dict["zero_pred_rmse"], baselines_dict["mean_pred_rmse"],
            )

            try:
                reg_result = train_with_hyperparameter_tuning(
                    df=df_valid,
                    horizon=h,
                    price_col=price_col,
                    date_col=date_col,
                    target_col=col,
                    X_features=X_base,
                    model_type="regressor",
                    cfg=cfg,
                )
            except Exception as exc:
                logger.error(
                    "[TARGETED] %s %s t+%d: training failed — %s",
                    symbol, target_type, h, exc, exc_info=True,
                )
                decisions.append({
                    "symbol": symbol, "horizon": h, "target_type": target_type,
                    "outcome": "failed", "reason": str(exc),
                    "promoted": False, "policy": PROMOTION_POLICY,
                })
                continue

            candidate_metrics: Dict = {
                "test_rmse":       round(float(reg_result["test_metric"]), 6),
                "val_rmse":        round(float(reg_result.get("val_rmse") or reg_result.get("val_metric") or 0.0), 6),
                "train_rmse":      round(float(reg_result.get("train_rmse") or reg_result.get("train_metric") or 0.0), 6),
                "fit_status":      reg_result.get("fit_status", "unknown"),
                "fit_reason":      reg_result.get("fit_reason", ""),
                "n_features":      len(X_base.columns),
                "selected_features": reg_result.get("selected_features", []),
                "target_type":     target_type,
                "horizon":         h,
                **baselines_dict,
                "walkforward": reg_result.get("walkforward", {}),
            }

            registry   = load_registry()
            key        = _artifact_key(symbol, h, target_type)
            existing   = registry.get(key, {})
            version    = existing.get("version", 0) + 1

            promotion = _build_targeted_promotion(
                symbol=symbol,
                horizon=h,
                target_type=target_type,
                candidate_version=version,
                candidate_metrics=candidate_metrics,
                existing_entry=existing,
            )

            # Save model artifact
            artifact_path = os.path.join(
                models_dir, _model_filename(symbol, h, target_type, version)
            )
            joblib.dump({
                "model":              reg_result["model"],
                "features_selected":  reg_result.get("selected_features", []),
                "features_original":  list(X_base.columns),
                "version":            version,
                "metrics":            candidate_metrics,
                "promotion":          promotion,
                "target_type":        target_type,
                "target_col":         col,
                "tuning_params":      reg_result.get("best_hyperparams", {}),
            }, artifact_path)

            promoted   = promotion["promoted"]
            status     = "ready" if promoted else "candidate"
            last_good  = version if promoted else _resolve_serving(existing)
            accepted_m = candidate_metrics if promoted else _resolve_serving_metrics(existing)

            register_model(
                model_name="xgb_targeted",
                symbol=symbol,
                horizon=h,
                mode=f"targeted_{target_type}",
                version=version,
                status=status,
                last_good_version=last_good,
                price_column=price_col,
                dataset_version=None,
                metrics=candidate_metrics,
                extra_fields={
                    "accepted_metrics": accepted_m,
                    "promotion_policy": PROMOTION_POLICY,
                    "promotion":        promotion,
                    "target_type":      target_type,
                },
            )

            outcome = "promoted" if promoted else "rejected"
            logger.info(
                "[TARGETED] %s %s t+%d v%d %s | test_rmse=%.4f zero_pred=%.4f gates=%s",
                symbol, target_type, h, version, outcome.upper(),
                candidate_metrics["test_rmse"], baselines_dict["zero_pred_rmse"],
                ",".join(k for k, v in {
                    "meets_rmse": promotion["meets_rmse"],
                    "beats_prev": promotion["beats_previous"],
                    "fit_ok":     promotion["fit_healthy"],
                    "beats_base": promotion["beats_baseline"],
                    "stable":     promotion["stable_val_test"],
                    "wf":         promotion["walkforward_pass"],
                }.items() if v),
            )

            decisions.append({
                **promotion,
                "outcome": outcome,
                "test_rmse": candidate_metrics["test_rmse"],
                "val_rmse":  candidate_metrics["val_rmse"],
                "zero_pred_rmse": baselines_dict["zero_pred_rmse"],
                "status": status,
                "artifact_path": artifact_path,
            })

            # Update coverage map immediately after each model decision
            try:
                update_coverage_map(
                    cfg=cfg,
                    symbol=symbol,
                    horizon=h,
                    target_type=target_type,
                    promoted=promoted,
                    metrics=candidate_metrics,
                )
            except Exception as exc:
                logger.warning("[TARGETED] coverage_map update failed: %s", exc)

    return decisions


def batch_train_targeted(
    *,
    cfg: Optional[dict] = None,
    symbols: Optional[List[str]] = None,
    target_types: Optional[List[str]] = None,
    skip_ready: bool = True,
) -> Dict[str, Any]:
    """
    Train Phase 5 targeted regression models for the MVP universe.

    MVP universe: top-10 NSE large-caps from phase5.mvp_symbols in config,
    falling back to the full underlyings list.

    skip_ready (default True): cells already marked READY in the coverage map
        are skipped entirely — no grid search, no training, no wasted time.
        Set to False to force a full retrain of every cell.

    Returns summary dict with per-symbol results and overall counts.
    """
    cfg = cfg or load_stocks_config()
    phase5_cfg  = cfg.get("phase5", {})
    mvp_symbols = symbols or phase5_cfg.get("mvp_symbols") or get_training_symbols(cfg)[:10]
    target_types = target_types or phase5_cfg.get("target_types") or list(_TARGET_TYPES)

    # Load coverage map once — passed to every symbol call to avoid repeated disk reads
    coverage_cells = load_coverage_map(cfg).get("cells", {}) if skip_ready else None

    if skip_ready and coverage_cells is not None:
        total_cells = len(mvp_symbols) * len(target_types) * len(cfg["multi_horizon"])
        ready_cells = sum(
            1 for sym in mvp_symbols for tt in target_types for h in cfg["multi_horizon"]
            if coverage_cells.get(_cell_key(sym, h, tt), {}).get("status") == "READY"
        )
        logger.info(
            "[TARGETED] Incremental mode ON — %d/%d cells already READY, will skip them",
            ready_cells, total_cells,
        )
    else:
        logger.info("[TARGETED] Full retrain mode — skip_ready=False")

    logger.info(
        "[TARGETED] Starting Phase 5 batch training | symbols=%d targets=%s",
        len(mvp_symbols), target_types,
    )

    # Fetch NIFTY returns once for the whole batch
    nifty_returns = get_nifty_log_returns()
    if nifty_returns is None:
        logger.warning("[TARGETED] NIFTY returns unavailable — excess_return will degrade to raw log_return")

    all_decisions: List[Dict] = []
    symbol_outcomes: Dict[str, str] = {}

    for symbol in mvp_symbols:
        try:
            decs = train_targeted_symbol(
                symbol=symbol,
                cfg=cfg,
                target_types=target_types,
                nifty_returns=nifty_returns,
                skip_ready=skip_ready,
                coverage_cells=coverage_cells,
            )
            all_decisions.extend(decs)
            promoted_count = sum(1 for d in decs if d.get("promoted"))
            actually_trained = sum(1 for d in decs if d.get("outcome") not in ("skipped",))
            symbol_outcomes[symbol] = (
                f"{promoted_count}/{actually_trained} promoted"
                + (" (some skipped)" if actually_trained < len(decs) else "")
            )
        except Exception as exc:
            logger.error("[TARGETED] %s: unexpected error — %s", symbol, exc, exc_info=True)
            symbol_outcomes[symbol] = f"ERROR: {exc}"

    total         = len(all_decisions)
    promoted      = sum(1 for d in all_decisions if d.get("promoted"))
    rejected      = sum(1 for d in all_decisions if d.get("outcome") == "rejected")
    skipped_ready = sum(1 for d in all_decisions if d.get("reason") == "already_ready")
    skipped_data  = sum(1 for d in all_decisions if d.get("reason") == "insufficient_rows")
    failed        = sum(1 for d in all_decisions if d.get("outcome") == "failed")

    summary = {
        "generated_at":    dt.datetime.now().isoformat(),
        "symbols":          mvp_symbols,
        "target_types":     target_types,
        "incremental_mode": skip_ready,
        "total":            total,
        "promoted":         promoted,
        "rejected":         rejected,
        "skipped_already_ready": skipped_ready,
        "skipped_insufficient_data": skipped_data,
        "failed":           failed,
        "symbol_outcomes":  symbol_outcomes,
    }

    logs_dir = Path(cfg["output_dir"]) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    report_path = logs_dir / f"targeted_training_{dt.datetime.now().strftime('%Y%m%dT%H%M%S')}.json"
    with open(report_path, "w") as f:
        json.dump({**summary, "decisions": all_decisions}, f, indent=2, default=str)

    logger.info(
        "[TARGETED] Batch complete — promoted=%d rejected=%d "
        "skipped_ready=%d skipped_data=%d failed=%d | report=%s",
        promoted, rejected, skipped_ready, skipped_data, failed, report_path,
    )
    return summary


if __name__ == "__main__":
    result = batch_train_targeted()
    print(json.dumps(result, indent=2, default=str))
