from __future__ import annotations
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent.parent))

from services.brief import builder


def test_market_context_includes_global_block():
    snapshot = {"gift_nifty": {"value": 23110.0, "change_pct": 0.5}, "global_indices": []}
    with patch("services.brief.global_indices.get_global_market_snapshot", return_value=snapshot):
        ctx = builder._get_market_context()
    assert ctx.get("gift_nifty", {}).get("change_pct") == 0.5


def test_market_context_graceful_when_global_snapshot_absent():
    with patch("services.brief.global_indices.get_global_market_snapshot", return_value={"gift_nifty": None, "global_indices": []}):
        ctx = builder._get_market_context()
    assert ctx.get("gift_nifty") is None


def test_sanitize_action_items_drops_imperatives():
    items = [
        "Should you trim HDFCBANK given the run-up?",
        "BUY TCS now",
        "SELL RELIANCE immediately",
        "Hold INFY through the quarter",
        "Is the current allocation to financials appropriate?",
    ]
    safe = builder._sanitize_action_items(items)
    joined = " ".join(safe).lower()
    assert "buy " not in joined
    assert "sell " not in joined
    assert "should you trim hdfcbank" in joined
    assert "is the current allocation" in joined


def test_sanitize_action_items_preserves_socratic_questions():
    items = ["What would need to change for you to revisit this position?", "Are your largest holdings well-diversified?"]
    safe = builder._sanitize_action_items(items)
    assert len(safe) == 2
