"""
Phase 5 — Targeted Prediction Engine
--------------------------------------
Loads promoted targeted regression models (excess_return / vol_adj_return)
and returns predictions for a given symbol.

Only cells that are READY in the coverage map are served. All others
return NO_TRADE with a reason code.

Response contract
-----------------
{
  "symbol": "TCS",
  "prediction_date": "2026-05-11",
  "base_price": 2430.75,
  "regime": "SIDEWAYS",
  "predictions": {
    "excess_return": {
      "t1": {
        "status": "READY",
        "predicted_excess_return": 0.0023,
        "predicted_excess_return_pct": 0.23,
        "signal": "OUTPERFORM",       # OUTPERFORM | UNDERPERFORM | NEUTRAL
        "signal_strength": "moderate", # strong | moderate | weak
        "model_version": 2,
        "test_rmse": 0.0031,
        "zero_pred_rmse": 0.0051
      },
      "t5": { ... },
      ...
    },
    "vol_adj_return": { ... }
  },
  "coverage_summary": { "READY": 3, "EXPERIMENTAL": 1, "NO_MODEL": 4 }
}
"""

import os
from typing import Any, Dict, Optional

import joblib
import numpy as np
import pandas as pd

from core.config import load_stocks_config
from core.logging_utils import setup_logging
from services.learning.leakage_guard import strip_target_like_columns
from stocks.models.coverage_map import (
    load_coverage_map,
    _STATUS_READY,
    _STATUS_EXPERIMENTAL,
    _STATUS_NO_MODEL,
    _cell_key,
)
from stocks.models.predict_xgboost import load_features, detect_regime

logger = setup_logging("stocks.predict_targeted")

_TARGET_TYPES = ("excess_return", "vol_adj_return")


def _load_targeted_model(
    models_dir: str,
    symbol: str,
    horizon: int,
    target_type: str,
    version: int,
) -> Optional[Dict]:
    filename = f"xgb_{target_type}_t+{horizon}_{symbol}_v{version}.joblib"
    path = os.path.join(models_dir, filename)
    if not os.path.exists(path):
        logger.debug("[PREDICT-T] Model artifact not found: %s", path)
        return None
    try:
        return joblib.load(path)
    except Exception as exc:
        logger.warning("[PREDICT-T] Failed to load %s: %s", path, exc)
        return None


def _signal_from_value(value: float, target_type: str) -> Dict[str, str]:
    """
    Convert a raw prediction value to a qualitative signal.

    For excess_return: positive = outperforms NIFTY.
    For vol_adj_return: positive/large = good risk-adjusted return.
    Thresholds are intentionally conservative.
    """
    if target_type == "excess_return":
        if value > 0.003:
            return {"signal": "OUTPERFORM", "signal_strength": "strong"}
        elif value > 0.001:
            return {"signal": "OUTPERFORM", "signal_strength": "moderate"}
        elif value > -0.001:
            return {"signal": "NEUTRAL",    "signal_strength": "weak"}
        elif value > -0.003:
            return {"signal": "UNDERPERFORM", "signal_strength": "moderate"}
        else:
            return {"signal": "UNDERPERFORM", "signal_strength": "strong"}
    else:  # vol_adj_return
        if value > 0.0002:
            return {"signal": "OUTPERFORM", "signal_strength": "strong"}
        elif value > 0.00005:
            return {"signal": "OUTPERFORM", "signal_strength": "moderate"}
        elif value > -0.00005:
            return {"signal": "NEUTRAL",    "signal_strength": "weak"}
        elif value > -0.0002:
            return {"signal": "UNDERPERFORM", "signal_strength": "moderate"}
        else:
            return {"signal": "UNDERPERFORM", "signal_strength": "strong"}


def predict_targeted(
    symbol: str,
    *,
    cfg: Optional[dict] = None,
    target_types: Optional[list] = None,
) -> Dict[str, Any]:
    """
    Load Phase 5 targeted regression models and generate predictions.

    Only READY cells (promoted models) are served. EXPERIMENTAL and NO_MODEL
    cells return a NO_TRADE entry with an appropriate reason.
    """
    cfg          = cfg or load_stocks_config()
    target_types = target_types or list(_TARGET_TYPES)
    horizons     = cfg["multi_horizon"]
    models_dir   = os.path.join(cfg["output_dir"], "models")

    # Load features
    try:
        df = load_features(symbol, cfg)
    except Exception as exc:
        return {
            "symbol": symbol,
            "error": f"features_unavailable: {exc}",
            "predictions": {},
        }

    last_row     = df.iloc[-1]
    base_price   = float(last_row.get(cfg["price_column"], 0))
    pred_date    = str(last_row.get(cfg["date_column"], ""))
    regime       = detect_regime(df)

    # Build feature vector (last row, same strip as training)
    X = df.drop(
        columns=[cfg["price_column"], cfg["date_column"], "ticker", "ticker_x"],
        errors="ignore",
    ).select_dtypes(include=["number"])
    X = strip_target_like_columns(X, horizons)
    X_last = X.iloc[[-1]]

    coverage    = load_coverage_map(cfg)
    cells       = coverage.get("cells", {})
    predictions: Dict[str, Any] = {}
    cov_counts  = {_STATUS_READY: 0, _STATUS_EXPERIMENTAL: 0, _STATUS_NO_MODEL: 0}

    for target_type in target_types:
        horizon_preds: Dict[str, Any] = {}
        for h in horizons:
            key    = _cell_key(symbol, h, target_type)
            cell   = cells.get(key, {})
            status = cell.get("status", _STATUS_NO_MODEL)
            cov_counts[status] = cov_counts.get(status, 0) + 1

            if status != _STATUS_READY:
                horizon_preds[f"t{h}"] = {
                    "status":    status,
                    "no_trade":  True,
                    "reason":    f"coverage_status_{status.lower()}",
                }
                continue

            version = cell.get("version")
            if not version:
                horizon_preds[f"t{h}"] = {
                    "status":   _STATUS_NO_MODEL,
                    "no_trade": True,
                    "reason":   "no_version_in_coverage",
                }
                continue

            bundle = _load_targeted_model(models_dir, symbol, h, target_type, version)
            if bundle is None:
                horizon_preds[f"t{h}"] = {
                    "status":   _STATUS_NO_MODEL,
                    "no_trade": True,
                    "reason":   "model_artifact_missing",
                }
                continue

            model            = bundle["model"]
            selected_feats   = bundle.get("features_selected") or bundle.get("features_original") or []

            # Align feature columns
            missing = set(selected_feats) - set(X_last.columns)
            if missing:
                logger.warning(
                    "[PREDICT-T] %s %s t+%d: %d features missing from live frame",
                    symbol, target_type, h, len(missing),
                )
            X_pred = X_last.reindex(columns=selected_feats, fill_value=0.0)

            try:
                pred_value = float(model.predict(X_pred)[0])
            except Exception as exc:
                logger.warning("[PREDICT-T] %s %s t+%d inference failed: %s", symbol, target_type, h, exc)
                horizon_preds[f"t{h}"] = {
                    "status":   _STATUS_NO_MODEL,
                    "no_trade": True,
                    "reason":   f"inference_error: {exc}",
                }
                continue

            metrics = bundle.get("metrics", {})
            horizon_preds[f"t{h}"] = {
                "status":                    _STATUS_READY,
                "no_trade":                  False,
                f"predicted_{target_type}":  round(pred_value, 6),
                f"predicted_{target_type}_pct": round(pred_value * 100, 4),
                **_signal_from_value(pred_value, target_type),
                "model_version":             version,
                "test_rmse":                 metrics.get("test_rmse"),
                "zero_pred_rmse":            metrics.get("zero_pred_rmse"),
                "fit_status":                metrics.get("fit_status"),
            }

        predictions[target_type] = horizon_preds

    return {
        "symbol":           symbol,
        "prediction_date":  pred_date,
        "base_price":       base_price,
        "regime":           regime,
        "predictions":      predictions,
        "coverage_summary": cov_counts,
    }
