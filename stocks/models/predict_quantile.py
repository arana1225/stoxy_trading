"""
XGBoost Quantile Predictor
--------------------------

Loads the five quantile models for a (symbol, horizon) pair and returns:
  - median        : q50 log-return forecast (best single point estimate)
  - q10, q25, q75, q90 : full distribution quantiles (as log-returns)
  - band_50_pct   : [q25, q75] converted to % price moves
  - band_80_pct   : [q10, q90] converted to % price moves
  - p_gain_2pct   : P(log_return > ln(1.02)) ≈ P(return > +2%)
  - p_loss_2pct   : P(log_return < ln(0.98)) ≈ P(return < -2%)
  - scenario_label: "BULLISH" / "BEARISH" / "NEUTRAL" based on median + band

All quantile artifacts are versioned; the predictor resolves the latest version
automatically by scanning the models directory.  No model registry lookup is
required — quantile models are informational only (not subject to promotion gates).
"""

import os
import re
import joblib
import numpy as np
import pandas as pd
from typing import Any, Dict, List, Optional

from core.config import load_stocks_config
from core.logging_utils import setup_logging
from services.learning.leakage_guard import strip_target_like_columns

logger = setup_logging("stocks.predict_quantile")

QUANTILES: List[float] = [0.10, 0.25, 0.50, 0.75, 0.90]

_LOG_1_02 = np.log(1.02)   # log-return threshold for +2%
_LOG_0_98 = np.log(0.98)   # log-return threshold for -2%


def _q_tag(q: float) -> str:
    return f"q{int(round(q * 100))}"


def _find_latest_version(models_dir: str, symbol: str, h: int, q: float) -> Optional[int]:
    """Scan models directory and return the highest version for this (symbol, h, q)."""
    qtag = _q_tag(q)
    pattern = re.compile(
        rf"xgb_quantile_{re.escape(qtag)}_t\+{h}_{re.escape(symbol)}_v(\d+)\.joblib"
    )
    versions = [
        int(m.group(1))
        for f in os.listdir(models_dir)
        if (m := pattern.match(f)) is not None
    ]
    return max(versions) if versions else None


def _load_quantile_bundle(
    models_dir: str, symbol: str, h: int, q: float, version: int
) -> Dict[str, Any]:
    qtag = _q_tag(q)
    path = os.path.join(
        models_dir, f"xgb_quantile_{qtag}_t+{h}_{symbol}_v{version}.joblib"
    )
    if not os.path.exists(path):
        raise FileNotFoundError(f"Quantile artifact not found: {path}")
    return joblib.load(path)


def _resolve_features(bundle: Dict[str, Any]) -> List[str]:
    feats = bundle.get("features_selected") or bundle.get("features")
    if not feats:
        raise RuntimeError("Quantile artifact missing feature list")
    return list(feats)


def _scenario_label(median_log_ret: float, q10: float, q90: float) -> str:
    """Simple scenario label from median and 80% band."""
    if median_log_ret > _LOG_1_02 and q10 > _LOG_0_98:
        return "BULLISH"
    if median_log_ret < _LOG_0_98 and q90 < _LOG_1_02:
        return "BEARISH"
    return "NEUTRAL"


def _p_above_threshold(quantile_values: Dict[float, float], threshold: float) -> float:
    """
    Approximate P(log_return > threshold) by linear interpolation across quantiles.

    We have 5 (q, y_hat) pairs that define the empirical CDF.  Linear
    interpolation between adjacent quantile-value pairs gives a piecewise-linear
    CDF estimate.  P(Y > threshold) = 1 - CDF(threshold).
    """
    qs = sorted(quantile_values.keys())
    vals = [quantile_values[q] for q in qs]

    # CDF at threshold via piecewise-linear interpolation
    if threshold <= vals[0]:
        cdf = qs[0]
    elif threshold >= vals[-1]:
        cdf = qs[-1]
    else:
        for i in range(len(vals) - 1):
            if vals[i] <= threshold <= vals[i + 1]:
                span = vals[i + 1] - vals[i]
                if span < 1e-10:
                    cdf = (qs[i] + qs[i + 1]) / 2
                else:
                    t = (threshold - vals[i]) / span
                    cdf = qs[i] + t * (qs[i + 1] - qs[i])
                break
        else:
            cdf = qs[-1]

    return float(np.clip(1.0 - cdf, 0.0, 1.0))


def predict_scenarios(
    symbol: str,
    horizon: int,
    *,
    df: Optional[pd.DataFrame] = None,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Return probabilistic scenario for (symbol, horizon).

    Parameters
    ----------
    symbol  : NSE ticker
    horizon : one of [1, 5, 21, 63]
    df      : pre-loaded feature dataframe (optional — loaded from parquet if None)
    cfg     : stocks config dict (optional — loaded from yaml if None)

    Returns
    -------
    dict with keys:
      symbol, horizon, current_price, prediction_date,
      quantiles_log_return, band_50_pct, band_80_pct,
      p_gain_2pct, p_loss_2pct, scenario_label, model_version,
      error (only on failure)
    """
    if cfg is None:
        cfg = load_stocks_config()

    models_dir = os.path.join(cfg["output_dir"], "models")
    price_col = cfg["price_column"]
    date_col = cfg["date_column"]
    horizons = cfg.get("multi_horizon", [1, 5, 21, 63])

    # Load features if not provided
    if df is None:
        features_dir = os.path.join(cfg["output_dir"], "features")
        candidates = [
            os.path.join(features_dir, f"{symbol}_with_sentiment.parquet"),
            os.path.join(features_dir, f"{symbol}_features.parquet"),
        ]
        path = next((c for c in candidates if os.path.exists(c)), None)
        if path is None:
            return {
                "symbol": symbol, "horizon": horizon,
                "error": f"features_missing:{candidates[-1]}",
            }
        df = pd.read_parquet(path)
        df = strip_target_like_columns(
            df, horizons,
            extra_columns=[cfg.get("direction_column", "direction")],
        )
        df = df.sort_values(date_col).reset_index(drop=True)

    if df.empty:
        return {"symbol": symbol, "horizon": horizon, "error": "empty_features"}

    row = df.iloc[-1]
    current_price = float(row[price_col])
    prediction_date = row[date_col]

    # Find the latest model version (use first quantile as probe)
    version = _find_latest_version(models_dir, symbol, horizon, 0.5)
    if version is None:
        return {
            "symbol": symbol,
            "horizon": horizon,
            "current_price": current_price,
            "prediction_date": str(prediction_date),
            "error": "no_quantile_model_found",
        }

    quantile_log_returns: Dict[float, float] = {}
    errors: List[str] = []

    for q in QUANTILES:
        try:
            bundle = _load_quantile_bundle(models_dir, symbol, horizon, q, version)
            features = _resolve_features(bundle)

            missing = set(features) - set(df.columns)
            if missing:
                raise RuntimeError(f"missing features: {missing}")

            X_last = df[features].iloc[[-1]]
            if X_last.isna().any().any():
                nan_cols = X_last.columns[X_last.isna().any()].tolist()
                raise RuntimeError(f"NaN in features: {nan_cols}")

            log_ret = float(bundle["model"].predict(X_last)[0])
            quantile_log_returns[q] = log_ret

        except Exception as exc:
            logger.warning("[Q-PREDICT] %s t+%s %s: %s", symbol, horizon, _q_tag(q), exc)
            errors.append(f"{_q_tag(q)}:{exc}")

    if not quantile_log_returns:
        return {
            "symbol": symbol,
            "horizon": horizon,
            "current_price": current_price,
            "prediction_date": str(prediction_date),
            "error": f"all_quantile_predictions_failed: {errors}",
        }

    # Ensure quantiles are monotone (can drift slightly due to crossing)
    sorted_qs = sorted(quantile_log_returns.keys())
    vals = [quantile_log_returns[q] for q in sorted_qs]
    # Isotonic correction: enforce non-decreasing
    for i in range(1, len(vals)):
        if vals[i] < vals[i - 1]:
            vals[i] = vals[i - 1]
    quantile_log_returns = dict(zip(sorted_qs, vals))

    median_log_ret = quantile_log_returns.get(0.5, 0.0)
    q10 = quantile_log_returns.get(0.10, median_log_ret)
    q25 = quantile_log_returns.get(0.25, median_log_ret)
    q75 = quantile_log_returns.get(0.75, median_log_ret)
    q90 = quantile_log_returns.get(0.90, median_log_ret)

    # Convert log-returns to % price moves for display
    def _to_pct(log_ret: float) -> float:
        return round((np.exp(log_ret) - 1) * 100, 2)

    p_gain_2pct = _p_above_threshold(quantile_log_returns, _LOG_1_02)
    p_loss_2pct = float(1.0 - _p_above_threshold(quantile_log_returns, _LOG_0_98))

    label = _scenario_label(median_log_ret, q10, q90)

    result: Dict[str, Any] = {
        "symbol": symbol,
        "horizon": horizon,
        "current_price": round(current_price, 2),
        "prediction_date": str(prediction_date),
        "model_version": version,
        "quantiles_log_return": {
            _q_tag(q): round(quantile_log_returns[q], 6)
            for q in sorted_qs
            if q in quantile_log_returns
        },
        "quantiles_pct_move": {
            _q_tag(q): _to_pct(quantile_log_returns[q])
            for q in sorted_qs
            if q in quantile_log_returns
        },
        "band_50_pct": {
            "lo": _to_pct(q25),
            "hi": _to_pct(q75),
            "description": "50% confidence interval (Q25–Q75)",
        },
        "band_80_pct": {
            "lo": _to_pct(q10),
            "hi": _to_pct(q90),
            "description": "80% confidence interval (Q10–Q90)",
        },
        "median_pct_move": _to_pct(median_log_ret),
        "p_gain_2pct": round(p_gain_2pct, 3),
        "p_loss_2pct": round(p_loss_2pct, 3),
        "scenario_label": label,
    }

    if errors:
        result["partial_errors"] = errors

    return result


def predict_scenarios_all_horizons(
    symbol: str,
    *,
    df: Optional[pd.DataFrame] = None,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run predict_scenarios for all configured horizons."""
    if cfg is None:
        cfg = load_stocks_config()
    horizons: List[int] = cfg.get("multi_horizon", [1, 5, 21, 63])
    return {
        "symbol": symbol,
        "horizons": [
            predict_scenarios(symbol, h, df=df, cfg=cfg)
            for h in horizons
        ],
    }
