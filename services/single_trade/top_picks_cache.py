# services/single_trade/top_picks_cache.py

from typing import Dict, Any, Optional
import json
import os
from datetime import datetime, timedelta

CACHE_FILE = "output/top_picks_cache.json"
CACHE_TTL_HOURS = 24


def load_cache() -> Optional[Dict[str, Any]]:
    if not os.path.exists(CACHE_FILE):
        return None
    try:
        with open(CACHE_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return None


def is_cache_fresh(cache: Dict[str, Any]) -> bool:
    try:
        ts = datetime.fromisoformat(cache["as_of"])
        return datetime.utcnow() - ts < timedelta(hours=CACHE_TTL_HOURS)
    except Exception:
        return False


def save_cache(payload: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    with open(CACHE_FILE, "w") as f:
        json.dump(payload, f, indent=2)
