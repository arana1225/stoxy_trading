"""_fundamentals must skip present-but-empty columns (Screener-throttle resilience)."""
from __future__ import annotations

import pandas as pd
import pytest

from services.digest.symbol_digest import _fundamentals

pytestmark = [pytest.mark.contract]


def test_fundamentals_skips_present_but_all_nan_column():
    """`scrn_pe` exists but is NaN; `pe_ratio` has the real value.

    The candidate loop used to break on the first column that merely EXISTS, so a
    present-but-empty scrn_pe (what the throttled Screener scrape actually leaves
    behind) masked every later fallback and the metric silently vanished.
    """
    df = pd.DataFrame({
        "Date": pd.to_datetime(["2026-03-31"]),
        "close": [3000.0],
        "scrn_pe": [float("nan")],
        "pe_ratio": [27.5],
        "scrn_roe": [float("nan")],
        "return_on_equity": [18.25],
    })
    out = _fundamentals(df)
    assert out["pe_ratio"] == 27.5, out
    assert out["roe"] == 18.25, out


def test_fundamentals_derives_pe_from_close_over_eps():
    """With every direct P/E column empty, P/E is derived from close / fund_eps.

    This is the real on-disk state of the feature parquets: scrn_pe and
    fund_metric_pe_ttm are 100% NaN across the universe (throttled Screener
    scrape) while close and fund_eps stay fresh. P/E must degrade to a computed
    figure rather than vanish from the digest and comparison panel.
    """
    df = pd.DataFrame({
        "Date": pd.to_datetime(["2026-03-31"]),
        "close": [2720.0],
        "scrn_pe": [float("nan")],
        "fund_metric_pe_ttm": [float("nan")],
        "fund_eps": [136.0],
    })
    out = _fundamentals(df)
    assert out["pe_ratio"] == 20.0, out


def test_fundamentals_does_not_derive_pe_from_nonpositive_eps():
    """Loss-making company: negative/zero EPS must not yield a bogus P/E."""
    for eps in (0.0, -12.5):
        df = pd.DataFrame({
            "Date": pd.to_datetime(["2026-03-31"]),
            "close": [500.0],
            "scrn_pe": [float("nan")],
            "fund_eps": [eps],
        })
        assert _fundamentals(df)["pe_ratio"] is None, f"eps={eps}"


@pytest.mark.parametrize("close,eps", [
    (1065.45, 0.23),   # real INFY parquet row: fund_eps is unit-inconsistent
    (500.0, 0.01),     # P/E ~50,000
])
def test_fundamentals_suppresses_implausible_derived_pe(close, eps):
    """A derived P/E outside sane equity bounds is withheld, not published.

    fund_eps is NOT unit-consistent across the universe: TCS/HDFCBANK carry an
    annual per-share figure (29-136) while INFY carries 0.18-0.77, which derives
    a P/E of ~4632 for a stock that actually trades near 24x. Publishing that is
    worse than publishing nothing — it is a confidently wrong number on a
    valuation screen. Out-of-band results must degrade to None.
    """
    df = pd.DataFrame({
        "Date": pd.to_datetime(["2026-03-31"]),
        "close": [close],
        "scrn_pe": [float("nan")],
        "fund_eps": [eps],
    })
    assert _fundamentals(df)["pe_ratio"] is None


def test_fundamentals_keeps_plausible_derived_pe():
    """The guard must not throw away legitimate values (TCS ~15.7x)."""
    df = pd.DataFrame({
        "Date": pd.to_datetime(["2026-03-31"]),
        "close": [2129.80],
        "scrn_pe": [float("nan")],
        "fund_eps": [136.01],
    })
    assert _fundamentals(df)["pe_ratio"] == 15.66
