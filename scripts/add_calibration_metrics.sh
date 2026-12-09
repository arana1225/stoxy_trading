#!/usr/bin/env bash
# scripts/add_calibration_metrics.sh
# Adds calibration utilities (ECE/Brier), recommendation metrics, and an internal dashboard router.

set -euo pipefail

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"

write_file() {
  local path="$1"
  local marker="$2"
  mkdir -p "$(dirname "$path")"
  # shellcheck disable=SC2016
  cat > "$path" <<'__EOF__'
__EOF__
  # Replace placeholder with actual content
  # shellcheck disable=SC2001
  sed -i.bak "1,1s|__CONTENT_MARKER__|$marker|" "$path" && rm -f "${path}.bak"
  echo "ADD: $path"
}

# 1) stocks/backtesting/ece_calibration.py
mkdir -p "$ROOT/stocks/backtesting"
cat > "$ROOT/stocks/backtesting/ece_calibration.py" <<'PY'
"""
ECE & Brier utilities for binary classification calibration (direction UP=1 / DOWN=0).
"""

from __future__ import annotations
import numpy as np
from typing import Dict, Optional


def brier_score(probs: np.ndarray, labels: np.ndarray) -> float:
    """
    Brier score = mean squared error between predicted probability and actual label (0/1).
    Lower is better.
    """
    p = np.asarray(probs, dtype=float)
    y = np.asarray(labels, dtype=float)
    if p.shape != y.shape or p.size == 0:
        return float("nan")
    return float(np.mean((p - y) ** 2))


def expected_calibration_error(
    probs: np.ndarray,
    labels: np.ndarray,
    n_bins: int = 10,
    strategy: str = "uniform",
) -> float:
    """
    ECE with uniform binning (default).
    ECE = sum_k (|bin_k|/N) * |acc(bin_k) - conf(bin_k)|
    """
    p = np.asarray(probs, dtype=float)
    y = np.asarray(labels, dtype=float)
    if p.shape != y.shape or p.size == 0:
        return float("nan")

    if strategy != "uniform":
        # Keep it simple for now; uniform is robust and fast.
        strategy = "uniform"

    # Clip to [0,1] just in case
    p = np.clip(p, 0.0, 1.0)
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    idx = np.digitize(p, bins) - 1
    idx[idx == n_bins] = n_bins - 1  # right-edge safety

    ece = 0.0
    N = float(p.size)
    for b in range(n_bins):
        m = idx == b
        if not np.any(m):
            continue
        conf = float(np.mean(p[m]))
        acc = float(np.mean(y[m]))
        w = float(np.mean(m))
        ece += w * abs(acc - conf)
    return float(ece)


def calibration_report(
    probs: np.ndarray,
    labels: np.ndarray,
    n_bins: int = 10,
) -> Dict[str, float]:
    """
    Convenience wrapper returning both Brier and ECE.
    """
    return {
        "brier": brier_score(probs, labels),
        "ece": expected_calibration_error(probs, labels, n_bins=n_bins),
    }
PY
echo "ADD: stocks/backtesting/ece_calibration.py"

# 2) stocks/backtesting/recommendation_metrics.py
cat > "$ROOT/stocks/backtesting/recommendation_metrics.py" <<'PY'
"""
Recommendation accuracy metrics per horizon.
Expects columns:
  - model_recommendation_t+{h} (Buy/Hold/Sell)
  - actual_recommendation_t+{h} (Buy/Hold/Sell)
Optional for direction calibration:
  - confidence_score (0..1)
  - actual_direction (0/1)
"""

from __future__ import annotations
from typing import Dict, List, Tuple
import numpy as np
import pandas as pd


def recommendation_accuracy_by_horizon(
    df: pd.DataFrame,
    horizons: List[int],
    model_prefix: str = "model_recommendation_t+",
    actual_prefix: str = "actual_recommendation_t+",
) -> pd.DataFrame:
    """
    Returns a DataFrame with columns: horizon, total, correct, accuracy
    """
    rows = []
    for h in horizons:
        pred_col = f"{model_prefix}{h}"
        act_col = f"{actual_prefix}{h}"
        if pred_col not in df.columns or act_col not in df.columns:
            rows.append({"horizon": h, "total": 0, "correct": 0, "accuracy": np.nan})
            continue
        m = df[pred_col].notna() & df[act_col].notna()
        total = int(m.sum())
        if total == 0:
            rows.append({"horizon": h, "total": 0, "correct": 0, "accuracy": np.nan})
            continue
        correct = int((df.loc[m, pred_col] == df.loc[m, act_col]).sum())
        rows.append(
            {
                "horizon": h,
                "total": total,
                "correct": correct,
                "accuracy": correct / total if total else np.nan,
            }
        )
    return pd.DataFrame(rows)


def direction_calibration_inputs(
    df: pd.DataFrame,
    prob_col: str = "confidence_score",
    actual_col: str = "actual_direction",
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Extracts probabilities and labels if present; returns empty arrays otherwise.
    """
    if prob_col in df.columns and actual_col in df.columns:
        p = df[prob_col].astype(float).to_numpy()
        y = df[actual_col].astype(float).to_numpy()
        return p, y
    return np.array([]), np.array([])
PY
echo "ADD: stocks/backtesting/recommendation_metrics.py"

# 3) api/routers/dashboard.py (internal-only monitoring)
mkdir -p "$ROOT/api/routers"
cat > "$ROOT/api/routers/dashboard.py" <<'PY'
from __future__ import annotations
import os
from typing import Dict, List, Optional

import pandas as pd
from fastapi import APIRouter, Query

from core.config import load_stocks_config
from stocks.backtesting.ece_calibration import calibration_report
from stocks.backtesting.recommendation_metrics import (
    recommendation_accuracy_by_horizon,
    direction_calibration_inputs,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _results_dir(cfg: Dict) -> str:
    base = cfg.get("output_dir", "stocks/outputs")
    return os.path.join(base, "backtests", "results")


def _load_predictions(results_dir: str, symbol: Optional[str] = None) -> Dict[str, pd.DataFrame]:
    """
    Loads available model prediction CSVs for a symbol (or all symbols).
    Supports *_xgb_predictions.csv, *_lstm_predictions.csv, *_transformer_predictions.csv
    """
    dfs: Dict[str, pd.DataFrame] = {}
    if not os.path.isdir(results_dir):
        return dfs

    def maybe_load(path: str) -> Optional[pd.DataFrame]:
        if os.path.exists(path):
            try:
                return pd.read_csv(path)
            except Exception:
                return None
        return None

    if symbol:
        for m in ("xgb", "lstm", "transformer"):
            p = os.path.join(results_dir, f"{symbol}_{m}_predictions.csv")
            df = maybe_load(p)
            if df is not None and not df.empty:
                dfs[m.upper()] = df
        return dfs

    # load all symbols by model type, keyed as MODEL__SYMBOL
    for fname in os.listdir(results_dir):
        if not fname.endswith("_predictions.csv"):
            continue
        path = os.path.join(results_dir, fname)
        parts = fname.split("_")
        if len(parts) < 3:
            continue
        symbol_key = parts[0]
        model_key = parts[1].upper()  # xgb/lstm/transformer → XGB/LSTM/TRANSFORMER
        df = maybe_load(path)
        if df is not None and not df.empty:
            dfs[f"{model_key}__{symbol_key}"] = df
    return dfs


@router.get("/metrics")
def metrics(
    symbol: Optional[str] = Query(default=None),
    n_bins: int = Query(default=10, ge=2, le=50),
    horizons: Optional[str] = Query(default=None, description="Comma-separated horizons, e.g. 1,5,21,63"),
):
    """
    Internal-only metrics endpoint:
      - Direction calibration (Brier, ECE)
      - Recommendation accuracy per horizon
    """
    cfg = load_stocks_config()
    results_dir = _results_dir(cfg)
    wanted_horizons: List[int] = [1, 5, 21, 63]
    if horizons:
        try:
            wanted_horizons = [int(x.strip()) for x in horizons.split(",") if x.strip()]
        except Exception:
            pass

    loaded = _load_predictions(results_dir, symbol=symbol)
    out: Dict[str, dict] = {}

    for key, df in loaded.items():
        # Calibration (if columns present)
        probs, labels = direction_calibration_inputs(df)
        calib = calibration_report(probs, labels, n_bins=n_bins) if probs.size else {"brier": None, "ece": None}

        # Recommendation accuracy
        rec_acc_df = recommendation_accuracy_by_horizon(df, wanted_horizons)
        out[key] = {
            "calibration": calib,
            "recommendation_accuracy": rec_acc_df.to_dict(orient="records"),
            "rows": int(df.shape[0]),
        }

    return {
        "results_dir": results_dir,
        "symbols": symbol or "ALL",
        "n_bins": n_bins,
        "horizons": wanted_horizons,
        "models": sorted(list(loaded.keys())),
        "metrics": out,
    }


@router.get("/ping")
def ping():
    return {"ok": True}
PY
echo "ADD: api/routers/dashboard.py"

echo "Done. Next steps:"
echo "  1) Ensure FastAPI includes the new router:"
echo "       from api.routers import dashboard"
echo "       app.include_router(dashboard.router)"
echo "  2) Re-run backtests to generate CSVs under \$(output_dir)/backtests/results/"
echo "  3) Hit:  GET /dashboard/metrics?horizons=1,5,21,63"
