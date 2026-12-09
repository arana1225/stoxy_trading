# services/learning/adaptive_retrain.py
"""
Adaptive Retraining Engine — Stoxy MVP
--------------------------------------

This version is fully integrated with:
  - The new specialized model registry
  - Per-symbol, per-horizon XGBoost specialized models
  - Drift detection
  - Backtesting + threshold guards
  - Model versioning & last_good fallback
"""

import os
import json
import shutil
import subprocess
import datetime as dt

from services.learning.drift import drift_flags
from services.learning.performance_tracker import (
    log_performance,
    _DEFAULT_THRESHOLDS as THRESHOLDS,
)

from services.learning.model_registry import (
    load_registry,
    save_registry,
    register_model,
    get_model_info,
)

from stocks.backtesting.backtest_stocks import run_backtest

# ---------------------------------------------------------------------
# Train scripts mapped to model families (XGB/LSTM/Transformer)
# ---------------------------------------------------------------------
TRAIN_SCRIPTS = {
    "xgboost": "stocks/models/train_xgboost_model.py",
    "lstm": "stocks/models/train_lstm_model.py",
    "transformer": "stocks/models/train_transformer_model.py",
}

# ---------------------------------------------------------------------
# MAIN ENTRY — Adaptive Retraining
# ---------------------------------------------------------------------


def retrain_if_drift(window_days: int = 30, dry_run: bool = False):
    """
    Checks drift flags → retrains selected model families.
    Now registry-aware and horizon-aware.
    """
    flags = drift_flags(window_days)
    drifted = [m for m, flg in flags.items() if flg]

    if not drifted:
        print(
            f"[AdaptiveRetrain] ✅ No drift detected ({window_days}d window).")
        return {"status": "no_drift", "flags": flags}

    print(f"[AdaptiveRetrain] Drift detected in models: {drifted}")

    registry = load_registry()
    backup_registry_path = f"{os.getenv('MODEL_REGISTRY_FILE','model_registry.json')}.bak"
    shutil.copy2(os.getenv("MODEL_REGISTRY_FILE", "model_registry.json"), backup_registry_path) \
        if os.path.exists(os.getenv("MODEL_REGISTRY_FILE", "model_registry.json")) else None

    results = {}

    for model_family in drifted:
        script = TRAIN_SCRIPTS.get(model_family)
        if not script:
            results[model_family] = "skipped_no_script"
            continue

        # Determine new version for this family
        old_entry = registry.get(model_family, {})
        prev_version = int(old_entry.get("version", 0))
        new_version = prev_version + 1

        if dry_run:
            results[model_family] = f"would_retrain_v{new_version}"
            continue

        # Run trainer
        print(
            f"[AdaptiveRetrain] 🚀 Retraining {model_family} → v{new_version}")

        try:
            subprocess.run(["python3", script], check=True)
        except subprocess.CalledProcessError as e:
            results[model_family] = {"status": "script_error", "error": str(e)}
            continue

        # -----------------------------------------------------------------
        # Backtest new version (specialized or multi)
        # -----------------------------------------------------------------
        try:
            metrics = run_backtest(
                model_name=model_family, version=new_version)
        except Exception as e:
            print(
                f"[AdaptiveRetrain] ❌ Backtest failed for {model_family}: {e}")
            results[model_family] = {"status": "backtest_failed"}
            continue

        # log history
        log_performance(model_family, new_version, metrics)

        # Threshold checks
        if not _check_thresholds(model_family, new_version, metrics):
            results[model_family] = {"status": "threshold_fail"}
            continue

        # -----------------------------------------------------------------
        # REGISTRY UPDATE — Specialized Aware
        # -----------------------------------------------------------------
        # We update *both*:
        #   - the family entry (xgboost)
        #   - specialized entries (per stock / per horizon)
        # because specialized models belong to this family
        # -----------------------------------------------------------------
        updated_keys = []

        # Family-level entry update (legacy compatible)
        registry[model_family] = {
            "version": new_version,
            "last_retrain": dt.datetime.now().isoformat(),
            "reason": "drift",
        }

        # Update specialized entries (symbol, horizon)
        for key, info in registry.items():
            if key.startswith(model_family) or model_family in key:
                # Only update version for entries belonging to this family
                if isinstance(info, dict):
                    info["version"] = new_version
                    info["last_retrain"] = dt.datetime.now().isoformat()
                    updated_keys.append(key)

        save_registry(registry)

        results[model_family] = {
            "status": "retrained",
            "version": new_version,
            "updated_keys": updated_keys,
            "metrics": metrics,
        }

    return {
        "status": "completed",
        "flags": flags,
        "results": results,
    }


# ---------------------------------------------------------------------
# THRESHOLD GUARD
# ---------------------------------------------------------------------
def _check_thresholds(model_family: str, version: int, metrics: dict) -> bool:
    """
    Accepts model only if all required horizons pass accuracy/RMSE threshold.
    """
    all_pass = True

    for hz, acc in metrics.items():
        th = THRESHOLDS.get(hz, 0.55)
        if acc is None or acc < th:
            print(
                f"[AdaptiveRetrain] ⚠️ FAIL {model_family} v{version}: {hz} → acc={acc}, thr={th}")
            all_pass = False

    if all_pass:
        print(
            f"[AdaptiveRetrain] ✅ PASSED thresholds for {model_family} v{version}")

    return all_pass
