"""
Lightweight loader for interpretation profiles from stocks/stocks_config.yaml.
Use get_profile("balanced") to retrieve per-profile thresholds.
"""
from pathlib import Path
from typing import Dict, Any
import yaml

_CFG_PATH = Path("stocks/stocks_config.yaml")
_CACHE: Dict[str, Any] = {}

def load_profiles(cfg_path: Path = _CFG_PATH) -> Dict[str, Any]:
    global _CACHE
    if _CACHE:
        return _CACHE
    try:
        with open(cfg_path, "r") as f:
            cfg = yaml.safe_load(f) or {}
        _CACHE = (cfg.get("interpretation_params") or {}).get("profiles", {}) or {}
    except Exception:
        _CACHE = {}
    return _CACHE

def get_profile(name: str = "balanced") -> Dict[str, Any]:
    profiles = load_profiles()
    return profiles.get(name, {})
