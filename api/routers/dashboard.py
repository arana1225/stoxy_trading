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
    Supports *_xgb_predictions.csv, *_lstm_predictionps.csv, *_transformer_predictions.csv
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
        # xgb/lstm/transformer → XGB/LSTM/TRANSFORMER
        model_key = parts[1].upper()
        df = maybe_load(path)
        if df is not None and not df.empty:
            dfs[f"{model_key}__{symbol_key}"] = df
    return dfs


@router.get("/metrics")
def metrics(
    symbol: Optional[str] = Query(default=None),
    n_bins: int = Query(default=10, ge=2, le=50),
    horizons: Optional[str] = Query(
        default=None, description="Comma-separated horizons, e.g. 1,5,21,63"),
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
            wanted_horizons = [int(x.strip())
                               for x in horizons.split(",") if x.strip()]
        except Exception:
            pass

    loaded = _load_predictions(results_dir, symbol=symbol)
    out: Dict[str, dict] = {}

    for key, df in loaded.items():
        # Calibration (if columns present)
        probs, labels = direction_calibration_inputs(df)
        calib = calibration_report(probs, labels, n_bins=n_bins) if probs.size else {
            "brier": None, "ece": None}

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
