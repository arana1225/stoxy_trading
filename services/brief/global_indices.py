"""Reader for Gift Nifty + global indices snapshot used by the Daily Brief.

Data is produced by stocks/data_ingestion/fetch_global_macro.py (cron) and
cached as global_snapshot.json. All fields optional — the brief renders without them.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("stoxy.brief.global_indices")

_REPO_ROOT = Path(__file__).parent.parent.parent
_SNAPSHOT = _REPO_ROOT / "stocks" / "outputs" / "macro" / "global_snapshot.json"


def _read_cached() -> Optional[dict]:
    if not _SNAPSHOT.exists():
        return None
    try:
        with open(_SNAPSHOT) as f:
            return json.load(f)
    except Exception as exc:
        logger.debug("global snapshot read failed: %s", exc)
        return None


def get_global_market_snapshot() -> dict[str, Any]:
    data = _read_cached()
    if not data:
        return {"gift_nifty": None, "global_indices": []}
    return {
        "gift_nifty": data.get("gift_nifty"),
        "global_indices": data.get("global_indices") or [],
    }
