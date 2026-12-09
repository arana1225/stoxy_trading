"""Contract: the digest benchmarks valuation against the stock's SECTOR (B03).

Benchmark gap B03: asked "TCS P/E vs its sector?", Stoxy compared P/E to the
NIFTY *universe* median (wrong benchmark) while Perplexity compared to the IT
sector. The fix is "correction + combine": surface a sector-peer P/E and ROE
median (lead) alongside the universe median (secondary context), both grounded in
real per-symbol data so the LLM never invents a sector average.
"""
from __future__ import annotations

import pandas as pd
import pytest

from core.config import load_stocks_config
from services.digest.symbol_digest import (
    _load_features,
    _sector_fundamental_medians,
    build_symbol_digest,
)

pytestmark = [pytest.mark.contract]


@pytest.mark.requires_generated_data
def test_sector_medians_for_tcs_are_from_it_peers():
    cfg = load_stocks_config()
    df = _load_features("TCS", cfg)
    assert df is not None and not df.empty, "TCS fixture parquet required"

    med = _sector_fundamental_medians("TCS", df, cfg)
    assert med["sector"] == "Technology"
    # Computed from covered IT peers (TCS/INFY/HCLTECH/TECHM/WIPRO), not the universe.
    assert med["sector_pe_median"] is not None and med["sector_pe_median"] > 0
    assert med["sector_roe_median"] is not None and med["sector_roe_median"] > 0
    assert med["sector_peer_count"] >= 3


@pytest.mark.requires_generated_data
def test_digest_carries_sector_and_universe_benchmarks_separately():
    digest = build_symbol_digest("TCS", include_summary=False)
    anchors = digest.get("fundamental_anchors") or {}
    # Correction: the sector benchmark exists...
    assert "sector_pe_median" in anchors
    assert anchors["sector_pe_median"] is not None and anchors["sector_pe_median"] > 0
    # Combine: the universe benchmark is still present as secondary context.
    assert "pe_median" in anchors
    # They are distinct benchmarks (IT peers vs the whole NIFTY universe).
    assert anchors["sector_pe_median"] != anchors["pe_median"]


@pytest.mark.requires_generated_data
def test_sector_medians_degrade_gracefully_for_unknown_sector():
    cfg = load_stocks_config()
    df = _load_features("TCS", cfg)
    df = df.copy()
    df.loc[df.index[-1], "sector"] = "Unknown"
    med = _sector_fundamental_medians("TCS", df, cfg)
    # No crash; sector echoed, medians may be None when no peers resolve.
    assert med["sector"] == "Unknown"
    assert "sector_pe_median" in med


def test_sector_pe_median_falls_back_to_price_over_eps(tmp_path):
    """Sector P/E survives a dead `scrn_pe` column (B03 robustness).

    The direct P/E columns (`scrn_pe`, `fund_metric_pe_ttm`) are populated by the
    Screener.in scrape, which throttles — in practice they go entirely NaN for the
    whole universe while `fund_eps` and `Close` stay fresh. Before this fallback the
    sector benchmark silently returned None (feature dead, no error), which is the
    exact failure the B03 fix was meant to remove. Derive P/E = Close / fund_eps so
    the benchmark degrades to a computed figure rather than to nothing.
    """
    cfg = load_stocks_config()
    features_dir = tmp_path / "features"
    features_dir.mkdir()

    # Two IT peers with NO direct P/E, but with Close + fund_eps present.
    for sym, close, eps in (("TCS", 3000.0, 100.0), ("INFY", 1500.0, 75.0)):
        pd.DataFrame({
            "Date": pd.to_datetime(["2026-03-31"]),
            "Close": [close],
            "sector": ["Technology"],
            "scrn_pe": [float("nan")],
            "scrn_roe": [float("nan")],
            "fund_eps": [eps],
        }).to_parquet(features_dir / f"{sym}_features.parquet")

    local_cfg = {**cfg, "output_dir": str(tmp_path)}
    df = pd.read_parquet(features_dir / "TCS_features.parquet")

    med = _sector_fundamental_medians("TCS", df, local_cfg)

    # TCS P/E = 3000/100 = 30, INFY = 1500/75 = 20 -> median 25.
    assert med["sector_pe_median"] == 25.0, med
