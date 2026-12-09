from __future__ import annotations
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent.parent))

from services.brief import global_indices as gi


def test_summary_shape_and_graceful_non_empty():
    fake = {
        "gift_nifty": {"value": 23110.0, "change_pct": 0.4},
        "global_indices": [{"name": "Dow", "change_pct": -0.2}],
    }
    with patch("services.brief.global_indices._read_cached", return_value=fake):
        out = gi.get_global_market_snapshot()
    assert out["gift_nifty"]["change_pct"] == 0.4
    assert out["global_indices"][0]["name"] == "Dow"


def test_returns_empty_when_no_data():
    with patch("services.brief.global_indices._read_cached", return_value=None):
        out = gi.get_global_market_snapshot()
    assert out == {"gift_nifty": None, "global_indices": []}


def test_returns_empty_when_cached_returns_partial():
    # Snapshot exists but has no gift_nifty key
    with patch("services.brief.global_indices._read_cached", return_value={"global_indices": []}):
        out = gi.get_global_market_snapshot()
    assert out["gift_nifty"] is None
    assert out["global_indices"] == []
