"""
Phase 5 — Coverage Map
-----------------------
Tracks per-(symbol, horizon, target_type, regime) model readiness.

Status values:
  READY        — a promoted model exists for this cell; predictions are served
  EXPERIMENTAL — a candidate (not-yet-promoted) model exists
  NO_MODEL     — no model was trained or all training attempts failed gates

The coverage map is a JSON file at:
    stocks/outputs/phase5/coverage_map.json

It is updated after every targeted training run and can be queried by
the API router to decide whether to serve a prediction or return NO_TRADE.

Schema of coverage_map.json
----------------------------
{
  "generated_at": "2026-05-11T...",
  "cells": {
    "<symbol>|<horizon>|<target_type>": {
      "symbol":      "TCS",
      "horizon":     5,
      "target_type": "excess_return",
      "status":      "READY",        # READY | EXPERIMENTAL | NO_MODEL
      "version":     3,
      "test_rmse":   0.0021,
      "zero_pred_rmse": 0.0045,
      "fit_status":  "healthy",
      "last_updated": "2026-05-11T..."
    },
    ...
  }
}
"""

import json
import os
import datetime as dt
from typing import Any, Dict, Optional

from core.logging_utils import setup_logging

logger = setup_logging("stocks.coverage_map")

_COVERAGE_FILENAME = "coverage_map.json"
_STATUS_READY        = "READY"
_STATUS_EXPERIMENTAL = "EXPERIMENTAL"
_STATUS_NO_MODEL     = "NO_MODEL"


def _coverage_path(cfg: dict) -> str:
    phase5_dir = os.path.join(cfg["output_dir"], "phase5")
    os.makedirs(phase5_dir, exist_ok=True)
    return os.path.join(phase5_dir, _COVERAGE_FILENAME)


def _cell_key(symbol: str, horizon: int, target_type: str) -> str:
    return f"{symbol}|{horizon}|{target_type}"


def load_coverage_map(cfg: dict) -> Dict[str, Any]:
    """Load the current coverage map from disk. Returns empty map if not found."""
    path = _coverage_path(cfg)
    if not os.path.exists(path):
        return {"generated_at": None, "cells": {}}
    try:
        with open(path) as f:
            return json.load(f)
    except Exception as exc:
        logger.warning("[COVERAGE] Failed to load coverage map: %s", exc)
        return {"generated_at": None, "cells": {}}


def _save_coverage_map(cfg: dict, coverage: Dict[str, Any]) -> None:
    path = _coverage_path(cfg)
    coverage["generated_at"] = dt.datetime.now().isoformat()
    with open(path, "w") as f:
        json.dump(coverage, f, indent=2, default=str)


def update_coverage_map(
    *,
    cfg: dict,
    symbol: str,
    horizon: int,
    target_type: str,
    promoted: bool,
    metrics: Dict[str, Any],
) -> None:
    """
    Update a single cell in the coverage map after a training run.
    Thread-safe for single-process use (no locking — training is sequential).
    """
    coverage = load_coverage_map(cfg)
    cells    = coverage.setdefault("cells", {})
    key      = _cell_key(symbol, horizon, target_type)

    existing = cells.get(key, {})

    if promoted:
        status  = _STATUS_READY
        version = metrics.get("version", (existing.get("version") or 0) + 1)
    else:
        # Preserve READY status if a previously promoted model exists
        if existing.get("status") == _STATUS_READY:
            status  = _STATUS_READY
            version = existing.get("version")
        else:
            status  = _STATUS_EXPERIMENTAL
            version = (existing.get("version") or 0) + 1

    cells[key] = {
        "symbol":         symbol,
        "horizon":        horizon,
        "target_type":    target_type,
        "status":         status,
        "version":        version,
        "test_rmse":      metrics.get("test_rmse"),
        "zero_pred_rmse": metrics.get("zero_pred_rmse"),
        "fit_status":     metrics.get("fit_status"),
        "last_updated":   dt.datetime.now().isoformat(),
    }

    _save_coverage_map(cfg, coverage)
    logger.info("[COVERAGE] %s → %s (v%s)", key, status, version)


def mark_no_model(
    *,
    cfg: dict,
    symbol: str,
    horizon: int,
    target_type: str,
    reason: str = "",
) -> None:
    """Mark a cell as NO_MODEL (used when training is skipped or persistently fails)."""
    coverage = load_coverage_map(cfg)
    cells    = coverage.setdefault("cells", {})
    key      = _cell_key(symbol, horizon, target_type)

    # Do not downgrade READY to NO_MODEL — only set NO_MODEL when no entry exists
    if cells.get(key, {}).get("status") == _STATUS_READY:
        return

    cells[key] = {
        "symbol":       symbol,
        "horizon":      horizon,
        "target_type":  target_type,
        "status":       _STATUS_NO_MODEL,
        "version":      None,
        "reason":       reason,
        "last_updated": dt.datetime.now().isoformat(),
    }
    _save_coverage_map(cfg, coverage)
    logger.info("[COVERAGE] %s → NO_MODEL (%s)", key, reason)


def get_cell_status(
    cfg: dict,
    symbol: str,
    horizon: int,
    target_type: str,
) -> str:
    """Return status string for a single cell: READY | EXPERIMENTAL | NO_MODEL."""
    coverage = load_coverage_map(cfg)
    key      = _cell_key(symbol, horizon, target_type)
    return coverage.get("cells", {}).get(key, {}).get("status", _STATUS_NO_MODEL)


def get_coverage_summary(cfg: dict) -> Dict[str, Any]:
    """
    Return a human-readable summary of the full coverage map.

    Returns dict with:
      total_cells, ready, experimental, no_model,
      ready_pct, cells (full detail list)
    """
    coverage = load_coverage_map(cfg)
    cells    = coverage.get("cells", {})

    ready  = sum(1 for c in cells.values() if c.get("status") == _STATUS_READY)
    exp    = sum(1 for c in cells.values() if c.get("status") == _STATUS_EXPERIMENTAL)
    no_mod = sum(1 for c in cells.values() if c.get("status") == _STATUS_NO_MODEL)
    total  = len(cells)

    return {
        "generated_at":  coverage.get("generated_at"),
        "total_cells":   total,
        "ready":         ready,
        "experimental":  exp,
        "no_model":      no_mod,
        "ready_pct":     round(100 * ready / total, 1) if total else 0.0,
        "cells":         list(cells.values()),
    }
