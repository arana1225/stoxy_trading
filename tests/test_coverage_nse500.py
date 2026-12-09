"""Coverage tiering is NSE-500-aware (scale-up): tail symbols degrade gracefully.

Once the app universe is NSE 500, a symbol in nse500_symbols.json but without a
feature parquet must be tier_3_minimal ("in universe, data not yet built"), NOT
out_of_coverage. Signal-grade (tier_1/2) stays gated on parquet/model existence,
so the focused set keeps full coverage while the tail degrades gracefully — the
Chat-v2 "thin stocks degrade gracefully" contract.
"""
from __future__ import annotations

import pytest

import services.coverage.coverage_levels as cl
from core.config import get_universe


def _an_nse500_tail_symbol() -> str:
    """A symbol that's in the NSE-500 universe but has no feature parquet."""
    for sym in get_universe():
        if not cl._has_feature_parquet(sym) and sym not in cl._NIFTY50_SYMBOLS:
            return sym
    pytest.skip("no uncovered NSE-500 tail symbol available")


def test_nse500_tail_symbol_is_tier3_not_out_of_coverage(monkeypatch):
    cl.clear_coverage_cache()
    sym = _an_nse500_tail_symbol()

    result = cl.get_coverage_level(sym)
    assert result["tier"] == "tier_3_minimal", (
        f"{sym} is in NSE-500 → must degrade to tier_3_minimal, got {result['tier']}"
    )
    assert result["tier"] != "out_of_coverage"


def test_truly_unknown_symbol_is_out_of_coverage(monkeypatch):
    cl.clear_coverage_cache()
    monkeypatch.setattr(cl, "_has_feature_parquet", lambda s: False)
    result = cl.get_coverage_level("ZZUNKNOWNXYZ")
    assert result["tier"] == "out_of_coverage"


def test_universe_is_nse500_scale(monkeypatch):
    cl.clear_coverage_cache()
    universe = cl._get_universe()
    # NSE-500 is ~500; the old 50-symbol config would fail this.
    assert len(universe) >= 400, f"coverage universe should be NSE-500 scale, got {len(universe)}"
