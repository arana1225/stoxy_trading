# services/learning/model_registry.py
"""
Unified Model Registry for Stoxy MVP
------------------------------------

Supports:
  - per-symbol, per-horizon specialized models
  - fallback to last_good_version when current version is not "ready"
  - feature-lock paths for inference correctness
  - horizon-level metrics (rmse, dir_acc, stability, etc.)
  - legacy single-model entries (backward compatible)

Never break existing behavior — Stoxy depends on this stability.
"""

import os
import json
import datetime as dt
from typing import Optional, Dict, Any, List


# === ENV CONFIG ===
REGISTRY_FILE = os.getenv("MODEL_REGISTRY_FILE", "model_registry.json")
ARTIFACT_DIR = os.getenv("MODEL_ARTIFACT_DIR", "artifacts")
MODEL_EXT = os.getenv("MODEL_EXT", ".joblib")


# ============================================================================
# LOW-LEVEL IO
# ============================================================================
def load_registry() -> Dict[str, Any]:
    """Safe JSON loader — never crashes Stoxy."""
    if not os.path.exists(REGISTRY_FILE):
        return {}

    try:
        with open(REGISTRY_FILE, "r") as f:
            return json.load(f)
    except json.JSONDecodeError:
        # Corruption recovery
        bak = f"{REGISTRY_FILE}.corrupt_{dt.datetime.utcnow().strftime('%Y%m%dT%H%M%S')}"
        try:
            os.rename(REGISTRY_FILE, bak)
        except Exception:
            pass
        return {}


def _atomic_write_json(path: str, data: Dict[str, Any]) -> None:
    """Atomic update — avoids half-written/corrupt registry."""
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def save_registry(reg: Dict[str, Any]) -> None:
    _atomic_write_json(REGISTRY_FILE, reg)


# ============================================================================
# KEY RESOLUTION (supports 15+ formats)
# ============================================================================
def _candidate_keys(model_name: str,
                    symbol: Optional[str],
                    horizon: Optional[int],
                    mode: Optional[str]) -> List[str]:
    """
    Generate lookup keys (most specific first).
    This allows freedom in naming across the repo without breaking compatibility.
    """
    cands = []

    # Most specific → horizon + symbol + mode
    if symbol and horizon:
        # 🔥 NEW: support specialized xgb naming (CRITICAL FIX)
        if model_name in ["xgboost", "xgb"]:
            cands.append(f"{symbol}_xgb_t+{horizon}_specialized")
            cands.append(f"{symbol}_xgb_t+{horizon}")

        # colon variants
        if mode:
            cands.append(f"{symbol}:{model_name}:t+{horizon}:{mode}")
        cands.append(f"{symbol}:{model_name}:t+{horizon}")

        # underscore variants
        if mode:
            cands.append(f"{symbol}_{model_name}_t+{horizon}_{mode}")
        cands.append(f"{symbol}_{model_name}_t+{horizon}")

    # Symbol-only
    if symbol:
        if mode:
            cands.append(f"{symbol}:{model_name}:{mode}")
        cands.append(f"{symbol}:{model_name}")
        if mode:
            cands.append(f"{symbol}_{model_name}_{mode}")
        cands.append(f"{symbol}_{model_name}")

    # Pure model_name fallback
    if mode:
        cands.append(f"{model_name}:{mode}")
        cands.append(f"{model_name}_{mode}")

    cands.append(model_name)

    # Deduplicate
    seen = set()
    ordered = []
    for k in cands:
        if k not in seen:
            seen.add(k)
            ordered.append(k)
    return ordered


def _key_to_filename(key: str) -> str:
    """Convert any key format to a safe filename base."""
    return key.replace(":", "_").replace("/", "_")


# ============================================================================
# PUBLIC API
# ============================================================================
def get_model_info(model_name: str,
                   symbol: Optional[str] = None,
                   horizon: Optional[int] = None,
                   mode: Optional[str] = None) -> Dict[str, Any]:
    """
    Fetch model metadata (backward compatible).
    Injects `_resolved_key` for downstream.
    """
    reg = load_registry()

    for key in _candidate_keys(model_name, symbol, horizon, mode):
        if key in reg:
            info = reg[key] or {}
            info["_resolved_key"] = key
            status = info.get("status", "ready")
            if status == "quarantined":
                # Quarantined entries must not serve predictions.
                # _effective_version=None signals the predictor to emit NO_TRADE.
                info["_effective_version"] = None
            elif status != "ready" and info.get("last_good_version") is not None:
                info["_effective_version"] = info.get("last_good_version")
            else:
                info["_effective_version"] = info.get("version")
            return info

    return reg.get(model_name, {})  # legacy fallback


def get_latest_model_path(model_name: str,
                          symbol: Optional[str] = None,
                          horizon: Optional[int] = None,
                          mode: Optional[str] = None) -> str:
    """
    Determine artifact path from registry.
    Uses last_good_version if status != "ready".
    """
    info = get_model_info(model_name, symbol, horizon, mode)
    if not info:
        raise RuntimeError(f"No registry entry found for model={model_name}, "
                           f"symbol={symbol}, horizon={horizon}, mode={mode}")

    version = info.get("version")
    status = info.get("status", "ready")
    last_good = info.get("last_good_version")
    resolved_key = info.get("_resolved_key") or model_name

    # Fail-safe fallback
    if status != "ready" and last_good is not None:
        version = last_good

    if version is None:
        raise RuntimeError(f"Registry entry '{resolved_key}' has no version.")

    # New artifact naming
    fname = f"{_key_to_filename(resolved_key)}_v{version}{MODEL_EXT}"
    path = os.path.join(ARTIFACT_DIR, fname)

    # Legacy fallback
    if not os.path.exists(path):
        legacy = os.path.join(
            ARTIFACT_DIR, f"{model_name}_v{version}{MODEL_EXT}")
        if os.path.exists(legacy):
            return legacy

    return path


def get_feature_list_path(model_name: str,
                          symbol: Optional[str] = None,
                          horizon: Optional[int] = None,
                          mode: Optional[str] = None) -> Optional[str]:
    """
    Return model-bound feature list; fallback to standard name.
    """
    info = get_model_info(model_name, symbol, horizon, mode)
    if not info:
        return None

    # If explicitly stored
    if info.get("feature_list"):
        return info["feature_list"]

    # Default guess
    key = info.get("_resolved_key") or model_name
    fname = f"{_key_to_filename(key)}_features.json"
    return os.path.join(ARTIFACT_DIR, fname)


# =============================================================================
# REGISTRATION / UPSERT
# =============================================================================
def register_model(model_name: str,
                   version: int,
                   *,
                   symbol: Optional[str] = None,
                   horizon: Optional[int] = None,
                   mode: Optional[str] = None,
                   status: str = "ready",
                   feature_list: Optional[str] = None,
                   price_column: Optional[str] = None,
                   metrics: Optional[Dict[str, Any]] = None,
                   trained_at_utc: Optional[str] = None,
                   dataset_version=None,
                   last_good_version: Optional[int] = None,
                   extra_fields: Optional[Dict[str, Any]] = None) -> str:
    """
    Upsert a registry entry.
    Selects a stable, predictable key (underscore format).
    """
    reg = load_registry()

    # Most specific and stable key
    if symbol and horizon:
        key = f"{symbol}_{model_name}_t+{horizon}" + \
            (f"_{mode}" if mode else "")
    elif symbol:
        key = f"{symbol}_{model_name}" + (f"_{mode}" if mode else "")
    else:
        key = model_name + (f"_{mode}" if mode else "")

    rec = reg.get(key, {})
    resolved_last_good_version = last_good_version
    if resolved_last_good_version is None and "last_good_version" in rec:
        resolved_last_good_version = rec.get("last_good_version")

    rec.update({
        "version": version,
        "status": status,
        "last_good_version": resolved_last_good_version,
        "feature_list": feature_list,
        "price_column": price_column,
        "horizon": horizon,
        "mode": mode,
        "metrics": metrics or {},
        "trained_at": trained_at_utc or dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    })

    if extra_fields:
        rec.update(extra_fields)

    reg[key] = rec
    save_registry(reg)
    return key


def list_registered(prefix: Optional[str] = None) -> List[str]:
    """Return all entry keys, optionally filtered by prefix."""
    reg = load_registry()
    keys = sorted(reg.keys())
    return [k for k in keys if (not prefix or k.startswith(prefix))]
