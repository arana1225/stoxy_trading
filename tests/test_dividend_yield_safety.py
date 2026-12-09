"""CD2 — dividend-yield must never resurface the 0.56 -> 56% unit bug.

Root cause (Y10): yfinance's `dividendYield` field has inconsistent units (0.56
means 0.56%, not a fraction); an old `<1 -> x100` heuristic turned 0.56 into 56%.

Locked invariants:
  - Yield is ALWAYS computed unit-safe as annual_rupees / price (never read from a
    provider `dividendYield` field).
  - Every surfacing path routes the percent through a single band clamp
    (`_clamp_dividend_yield_pct`), so an implausible value is suppressed, not served.
  - This holds for the in-universe digest block AND the out-of-universe lite digest.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

import services.digest.symbol_digest as sd


# --- shared clamp: the single guard every path uses --------------------------

@pytest.mark.parametrize("value,expected", [
    (None, None),
    (0.0, 0.0),
    (0.56, 0.56),     # a legit small yield passes through
    (3.68, 3.68),
    (15.0, 15.0),     # boundary — allowed
    (56.0, None),     # the bug value — suppressed
    (15.01, None),    # just over the band
    (-1.0, None),     # negative — nonsense
    (float("inf"), None),
    (float("nan"), None),
    ("x", None),      # non-numeric
])
def test_clamp_dividend_yield(value, expected):
    assert sd._clamp_dividend_yield_pct(value) == expected


# --- unit-safe compute: rupees / price, clamped ------------------------------

def test_yield_from_rupees_plausible():
    # 28 rupees on a 760 price ≈ 3.68%.
    assert sd._dividend_yield_from_rupees(28.0, 760.0) == 3.68


def test_yield_from_rupees_suppresses_implausible():
    # 500 on 100 = 500% -> suppressed (data error).
    assert sd._dividend_yield_from_rupees(500.0, 100.0) is None


@pytest.mark.parametrize("rupees,price", [(None, 100.0), (5.0, 0.0), (5.0, None), (5.0, -10.0)])
def test_yield_from_rupees_guards(rupees, price):
    assert sd._dividend_yield_from_rupees(rupees, price) is None


# --- in-universe dividend block: never trusts dividendYield, clamps -----------

def test_dividend_block_uses_rupees_not_dividendyield_field():
    # Even if a `dividendYield` field is present in raw, it must be ignored;
    # yield comes from annual_rupees / price.
    raw = {
        "annual_rupees": 28.0,
        "info_price": 760.0,
        "dividendYield": 56.0,   # the trap — must NOT be used
        "history": [{"date": "2025-07-01", "amount": 28.0}],
        "ttm_amount": 28.0,
    }
    out = sd._build_dividend_block("COALINDIA", raw, 760.0, "2026-06-19")
    assert out["yield_pct"] == 3.68


def test_dividend_block_suppresses_implausible():
    raw = {"annual_rupees": 500.0, "info_price": 100.0, "history": [], "ttm_amount": 500.0}
    out = sd._build_dividend_block("X", raw, 100.0, "2026-06-19")
    # implausible yield suppressed; with no history the block collapses to {}.
    assert out.get("yield_pct") is None


# --- _fundamentals: defensive clamp on a mis-unit'd feature column ------------

def test_fundamentals_clamps_bad_dividend_column():
    df = pd.DataFrame({
        "close": [100.0],
        "scrn_pe": [20.0],
        "fund_metric_dividend_yield_indicated": [56.0],  # mis-unit'd -> must suppress
    })
    out = sd._fundamentals(df)
    assert out["dividend_yield"] is None


def test_fundamentals_keeps_plausible_dividend_column():
    df = pd.DataFrame({
        "close": [100.0],
        "scrn_pe": [20.0],
        "fund_metric_dividend_yield_indicated": [1.5],
    })
    out = sd._fundamentals(df)
    assert out["dividend_yield"] == 1.5


# --- out-of-universe lite digest: the path that previously surfaced raw field -

def _fake_ticker(info: dict):
    tk = MagicMock()
    tk.info = info
    tk.history.return_value = pd.DataFrame()   # empty -> graceful, no early bail
    tk.news = []
    return tk


def test_lite_digest_ignores_raw_dividendyield_and_computes():
    # The trap: dividendYield=56 (bad), but rupees/price gives a plausible 0.56%.
    info = {
        "trailingAnnualDividendRate": 5.6,
        "currentPrice": 1000.0,
        "dividendYield": 56.0,        # must be ignored
        "sector": "X", "industry": "Y",
    }
    with patch("yfinance.Ticker", return_value=_fake_ticker(info)):
        out = sd.build_lite_digest("SOMESMALLCAP")
    dy = out.get("fundamentals", {}).get("dividend_yield")
    assert dy == 0.56          # computed, not the raw 56
    assert dy != 56.0


def test_lite_digest_suppresses_implausible_computed_yield():
    # rupees/price itself implausible (560 on 1000 = 56%) -> suppressed.
    info = {
        "trailingAnnualDividendRate": 560.0,
        "currentPrice": 1000.0,
        "dividendYield": 0.56,
        "sector": "X", "industry": "Y",
    }
    with patch("yfinance.Ticker", return_value=_fake_ticker(info)):
        out = sd.build_lite_digest("SOMESMALLCAP")
    assert out.get("fundamentals", {}).get("dividend_yield") is None
