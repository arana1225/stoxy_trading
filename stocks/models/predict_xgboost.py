#!/usr/bin/env python3
"""
Stoxy XGBoost Predictor (CORE ENGINE)
-------------------------------------

✔ PURE ML LOGIC ONLY
✔ No DB writes
✔ No API formatting
✔ No live price dependency
✔ Uses feature store (parquet)
✔ Supports multi-horizon prediction
✔ Model registry integrated
✔ Calibration + regime aware

Used by:
- Daily pipeline (for DB storage)
- Backtesting
"""

import os
import joblib
import numpy as np
import pandas as pd
from typing import Dict, Any

from core.config import load_stocks_config
from core.logging_utils import setup_logging
from services.learning.model_registry import get_model_info
from services.learning.leakage_guard import strip_target_like_columns
from stocks.calibration.calibrator import load_calibrator, apply_calibration
from stocks.explain.xgb_explain import friendly_explanation_from_importances

logger = setup_logging("stocks.predict_xgb")


# -------------------------------------------------------------------
# REGIME DETECTION (SINGLE SOURCE OF TRUTH)
# -------------------------------------------------------------------
def detect_regime(df: pd.DataFrame) -> str:
    vol = float(df["volatility"].iloc[-1])
    zscore = abs(float(df["zscore_close"].iloc[-1]))

    vol_threshold = df["volatility"].quantile(0.75)

    if vol > vol_threshold:
        return "HIGH_VOL"
    elif zscore >= 1:
        return "TRENDING"
    else:
        return "SIDEWAYS"


def detect_sector_regime(df: pd.DataFrame) -> str:
    """
    Infer sector momentum regime from sector-relative feature columns.

    Returns HIGH_VOL_SECTOR, TRENDING_SECTOR, or SIDEWAYS_SECTOR.
    Gracefully returns SIDEWAYS_SECTOR when sector features are absent/NaN.

    Decision rules (checked in order):
      1. sector_dispersion_21d > 75th-percentile of its own history → HIGH_VOL_SECTOR
      2. |sector_momentum_3m| >= 0.05 (±5% sector 3m return)     → TRENDING_SECTOR
      3. Otherwise                                                  → SIDEWAYS_SECTOR
    """
    try:
        row = df.iloc[-1]

        dispersion = row.get("sector_dispersion_21d")
        if dispersion is not None and not pd.isna(dispersion):
            disp_col = df["sector_dispersion_21d"].dropna()
            if len(disp_col) >= 10:
                disp_threshold = float(disp_col.quantile(0.75))
                if float(dispersion) > disp_threshold:
                    return "HIGH_VOL_SECTOR"

        momentum = row.get("sector_momentum_3m")
        if momentum is not None and not pd.isna(momentum):
            if abs(float(momentum)) >= 0.05:
                return "TRENDING_SECTOR"

        return "SIDEWAYS_SECTOR"
    except Exception:
        return "SIDEWAYS_SECTOR"


# -------------------------------------------------------------------
# LOAD FEATURES (STRICT SOURCE)
# -------------------------------------------------------------------
def load_features(symbol: str, cfg) -> pd.DataFrame:
    candidates = [
        os.path.join(cfg["output_dir"], "features",
                     f"{symbol}_with_sentiment.parquet"),
        os.path.join(cfg["output_dir"], "features",
                     f"{symbol}_features.parquet"),
    ]
    path = next(
        (candidate for candidate in candidates if os.path.exists(candidate)), None)

    if path is None:
        raise FileNotFoundError(
            f"[PREDICT] Features missing for {symbol}: {candidates[-1]}")

    df = pd.read_parquet(path)
    df = strip_target_like_columns(
        df,
        cfg.get("multi_horizon", [1, 5, 21, 63]),
        extra_columns=[cfg.get("direction_column", "direction")],
    )
    df = df.sort_values(cfg["date_column"]).reset_index(drop=True)

    if df.empty:
        raise ValueError(f"[PREDICT] Empty features for {symbol}")

    return df


def _resolve_features(bundle: Dict[str, Any]) -> list:
    """Read the model's selected feature list with legacy fallback.

    New artifacts (post training-and-governance fix) save `features_selected`.
    Legacy artifacts saved `features`. Returning the first non-empty match
    keeps inference compatible across the migration.
    """
    feats = bundle.get("features_selected") or bundle.get("features")
    if not feats:
        raise RuntimeError(
            "Artifact missing both 'features_selected' and 'features' keys"
        )
    return list(feats)


def _predict_from_frame(symbol: str, df: pd.DataFrame, cfg: dict) -> Dict[str, Any]:
    horizons = cfg.get("multi_horizon", [1, 5, 21, 63])
    price_col = cfg["price_column"]
    date_col = cfg["date_column"]
    models_dir = os.path.join(cfg["output_dir"], "models")

    row = df.iloc[-1]
    current_price = float(row[price_col])
    prediction_date = row[date_col]
    regime = detect_regime(df)
    sector_regime = detect_sector_regime(df)
    sector = str(row.get("sector") or "Unknown")
    sub_sector = str(row.get("sub_sector") or "")

    feature_snapshot = {
        "rsi": float(row.get("rsi", 0)),
        "macd": float(row.get("macd", 0)),
        "volatility": float(row.get("volatility", 0)),
        "zscore": float(row.get("zscore_close", 0)),
        "momentum": float(row.get("momentum", 0)),
    }

    result = {
        "symbol": symbol,
        "prediction_date": prediction_date,
        "base_price": current_price,
        "regime": regime,
        "sector": sector,
        "sub_sector": sub_sector,
        "sector_regime": sector_regime,
        "horizons": {},
        "feature_snapshot": feature_snapshot,
    }

    for h in horizons:
        model_info = {}
        version = None
        try:
            model_info = get_model_info("xgb", symbol, h, mode="specialized")
            version = model_info.get("_effective_version")
            if version is None:
                # quarantined or no ready model — emit NO_TRADE explicitly
                registry_status = model_info.get("status", "unknown")
                result["horizons"][h] = {
                    "direction": "NO_TRADE",
                    "confidence": 0.0,
                    "prob_up": 0.5,
                    "error": f"no_ready_model:{registry_status}",
                    "model_version": None,
                    "registry_status": registry_status,
                }
                continue

            reg_path = os.path.join(
                models_dir, f"xgb_close_t+{h}_{symbol}_v{version}.joblib")
            cls_path = os.path.join(
                models_dir, f"xgb_direction_t+{h}_{symbol}_v{version}.joblib")

            reg_bundle = joblib.load(reg_path)
            version_from_model = reg_bundle.get("version")
            if version_from_model:
                version = version_from_model
            reg = reg_bundle["model"]
            reg_feats = _resolve_features(reg_bundle)

            missing_reg = set(reg_feats) - set(df.columns)
            if missing_reg:
                raise RuntimeError(
                    f"[PREDICT] Missing regressor features for {symbol} t+{h}: {missing_reg}"
                )

            X_last_reg = df[reg_feats].iloc[[-1]]
            if X_last_reg.isna().any().any():
                nan_cols = X_last_reg.columns[X_last_reg.isna().any()].tolist()
                raise RuntimeError(
                    f"[PREDICT] NaN regressor features for {symbol} t+{h}: {nan_cols}"
                )
            expected_price = float(reg.predict(X_last_reg)[0])

            decision_threshold = 0.5
            try:
                cls_bundle = joblib.load(cls_path)
                clf = cls_bundle["model"]
                clf_feats = _resolve_features(cls_bundle)
                missing_clf = set(clf_feats) - set(df.columns)
                if missing_clf:
                    raise RuntimeError(
                        f"[PREDICT] Missing classifier features for {symbol} t+{h}: {missing_clf}"
                    )
                X_last_clf = df[clf_feats].iloc[[-1]]
                if X_last_clf.isna().any().any():
                    nan_cols = X_last_clf.columns[X_last_clf.isna().any()].tolist()
                    raise RuntimeError(
                        f"[PREDICT] NaN classifier features for {symbol} t+{h}: {nan_cols}"
                    )
                prob_up = float(clf.predict_proba(X_last_clf)[0][1])
                decision_threshold = float(cls_bundle.get("decision_threshold", 0.5))
            except Exception as cls_err:
                logger.warning(
                    f"[PREDICT] classifier load failed for {symbol} t+{h}: {cls_err}"
                )
                prob_up = 0.5

            predicted_return = (
                (expected_price - current_price) / current_price) * 100
            predicted_return = float(np.clip(predicted_return, -20, 20))

            # Confidence remains anchored at 0.5 to avoid breaking downstream UI;
            # see plan §2 "Calibrator dependency".
            confidence = abs(prob_up - 0.5) * 200
            confidence = float(np.clip(confidence, 0, 100))

            if confidence < 55:
                direction = "NO_TRADE"
            else:
                direction = "UP" if prob_up >= decision_threshold else "DOWN"

            result["horizons"][h] = {
                "expected_price": expected_price,
                "return_pct": predicted_return,
                "direction": direction,
                "confidence": confidence,
                "prob_up": prob_up,
                "decision_threshold": decision_threshold,
                "model_version": version,
                "registry_status": model_info.get("status", "ready"),
            }
        except Exception as e:
            logger.warning(f"[PREDICT] {symbol} t+{h} skipped: {e}")
            result["horizons"][h] = {
                "error": str(e),
                "model_version": version,
                "registry_status": model_info.get("status", "unknown"),
            }

    try:
        calibrator = load_calibrator(models_dir, symbol)
        for h in result["horizons"]:
            if "prob_up" not in result["horizons"][h]:
                continue
            raw = result["horizons"][h]["prob_up"]
            calibrated = apply_calibration(calibrator, raw)
            result["horizons"][h]["calibrated_confidence"] = float(calibrated)
    except Exception:
        pass

    logger.info(f"[PREDICT_CORE] {symbol} OK")
    return result


# -------------------------------------------------------------------
# CORE PREDICTOR
# -------------------------------------------------------------------
def predict_xgboost_core(symbol: str) -> Dict[str, Any]:

    cfg = load_stocks_config()
    df = load_features(symbol, cfg)
    return _predict_from_frame(symbol, df, cfg)


def predict_xgboost(symbol: str, features_df: pd.DataFrame | None = None) -> Dict[str, Any]:
    """Compatibility wrapper used by backtesting and older call sites."""
    cfg = load_stocks_config()
    if features_df is None:
        df = load_features(symbol, cfg)
    else:
        df = features_df.copy()
        df = strip_target_like_columns(
            df,
            cfg.get("multi_horizon", [1, 5, 21, 63]),
            extra_columns=[cfg.get("direction_column", "direction")],
        )
        df = df.sort_values(cfg["date_column"]).reset_index(drop=True)

    core_result = _predict_from_frame(symbol, df, cfg)
    horizon_one = core_result.get("horizons", {}).get(1, {})
    return {
        "symbol": symbol,
        "prediction_date": core_result.get("prediction_date"),
        "base_price": core_result.get("base_price"),
        "next_day_close": horizon_one.get("expected_price"),
        "direction": horizon_one.get("direction"),
        "confidence_score": horizon_one.get("confidence"),
        "regime": core_result.get("regime"),
        "horizons": core_result.get("horizons", {}),
        "raw": core_result,
    }
