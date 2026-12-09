"""Hermetic unit tests for the goal-based stock screener.

No network, no real parquet dependency: `_universe_latest`, `get_coverage_level`,
and `_dividends` are all patched at the screener-module boundary so the synthetic
universe fully determines expected matches.
"""

from __future__ import annotations

import pandas as pd
import pytest

from services.screener import screen_stocks
from services.screener import screener as screener_mod

# --- Synthetic universe -------------------------------------------------------
# 8 rows with hand-chosen values so the quantile cut points are predictable.
#
#   volatility ascending: 0.10 .. 0.45  → Q25 ≈ 0.1525 (A, B below it)
#   fund_return_on_equity:                Q75 ≈ 22.5    (top names well above)
#   scrn_pe:                              positive-only tercile (0.33) ≈ 11.6
#   momentum:                             Q67 cut near 0.18
#
# Designed cases:
#   A: low vol + high ROE   → matches risk=low
#   B: low vol + LOW ROE    → vol passes but ROE fails → EXCLUDED from risk=low
#                             (proves STRICT AND)
#   C: cheap P/E + high momentum
#   D: high momentum, mid everything
#   E: negative P/E (must be excluded from valuation=cheap)
#   F: tier_3_minimal coverage (must never appear)
#   G/H: filler high-vol / mid names
_ROWS = [
    # symbol, volatility, roe,  pe,    momentum, close
    ("AAA", 0.10, 30.0,  18.0, 0.05, 100.0),   # low vol + high ROE
    ("BBB", 0.11,  8.0,  20.0, 0.04, 200.0),   # low vol but LOW ROE
    ("CCC", 0.30, 15.0,   9.0, 0.25, 150.0),   # cheap P/E + high momentum
    ("DDD", 0.25, 14.0,  25.0, 0.22, 120.0),   # high momentum, expensive
    ("EEE", 0.28, 12.0,  -5.0, 0.10, 300.0),   # negative P/E
    ("FFF", 0.12, 28.0,  10.0, 0.30, 250.0),   # tier_3_minimal (gated out)
    ("GGG", 0.45, 25.0,  40.0, 0.02, 400.0),   # high vol, high ROE, expensive
    ("HHH", 0.20, 18.0,  30.0, 0.15, 180.0),   # mid everything
]

_COLUMNS = ["__symbol", "volatility", "fund_return_on_equity", "scrn_pe", "momentum", "close"]


def _make_universe() -> pd.DataFrame:
    return pd.DataFrame(_ROWS, columns=_COLUMNS)


@pytest.fixture
def patched_universe(monkeypatch):
    """Patch the screener's universe + coverage to the synthetic fixture.

    FFF is tier_3_minimal; everything else is tier_1_full. Dividends are NOT
    patched here (the no-dividend tests assert _dividends is never called).
    """
    monkeypatch.setattr(screener_mod, "_universe_latest", lambda: _make_universe())

    def fake_coverage(symbol):
        sym = str(symbol).upper()
        tier = "tier_3_minimal" if sym == "FFF" else "tier_1_full"
        return {"tier": tier, "symbol": sym}

    monkeypatch.setattr(screener_mod, "get_coverage_level", fake_coverage)
    return _make_universe()


def _symbols(result):
    return [c["symbol"] for c in result["candidates"]]


# --- 1. risk_level="low": STRICT low vol AND high ROE -------------------------

def test_risk_low_requires_both_low_vol_and_high_roe(patched_universe, monkeypatch):
    # Ensure _dividends is never touched on a non-dividend screen.
    div_mock = _spy_dividends(monkeypatch)

    result = screen_stocks({"risk_level": "low", "max_results": 5})
    syms = _symbols(result)

    # AAA is low vol (≤Q25) AND high ROE (≥Q75) → included.
    assert "AAA" in syms
    # BBB is low vol but LOW ROE → STRICT AND must exclude it.
    assert "BBB" not in syms
    # FFF is low-vol/high-ROE on paper but tier_3_minimal → gated out.
    assert "FFF" not in syms
    assert div_mock.call_count == 0


# --- 2. dividend_focus -------------------------------------------------------

def test_dividend_focus_keeps_only_yield_at_or_above_threshold(patched_universe, monkeypatch):
    yields = {"AAA": 4.97, "CCC": 1.10, "DDD": 0.0, "GGG": 3.20, "HHH": None}

    def fake_dividends(symbol, last_close=None):
        y = yields.get(str(symbol).upper())
        return {"yield_pct": y} if y is not None else {}

    div_mock = _spy_dividends(monkeypatch, side_effect=fake_dividends)

    result = screen_stocks({"dividend_focus": True, "max_results": 10})
    syms = _symbols(result)

    # AAA (4.97%) and GGG (3.20%) clear 2.0%; CCC (1.10%) and DDD (0.0%) do not.
    assert "AAA" in syms
    assert "GGG" in syms
    assert "CCC" not in syms
    assert "DDD" not in syms
    assert "HHH" not in syms  # no yield data
    # _dividends WAS called for the dividend screen.
    assert div_mock.call_count > 0
    # Evidence carries the matched yield, and a fit reason names it.
    aaa = next(c for c in result["candidates"] if c["symbol"] == "AAA")
    assert aaa["evidence"]["dividend_yield_pct"] == 4.97
    assert any("dividend yield" in r for r in aaa["fit_reasons"])


def test_dividends_not_called_when_dividend_focus_false(patched_universe, monkeypatch):
    div_mock = _spy_dividends(monkeypatch)
    screen_stocks({"risk_level": "high", "max_results": 5})
    assert div_mock.call_count == 0


# --- 3. valuation_pref="cheap" ----------------------------------------------

def test_valuation_cheap_keeps_bottom_tercile_excludes_nonpositive_pe(patched_universe, monkeypatch):
    _spy_dividends(monkeypatch)
    result = screen_stocks({"valuation_pref": "cheap", "max_results": 10})
    syms = _symbols(result)

    # CCC (P/E 9) is the cheapest positive name → included.
    assert "CCC" in syms
    # EEE has negative P/E → must be excluded (0 < pe guard).
    assert "EEE" not in syms
    # GGG (40) and DDD (25) are expensive → excluded.
    assert "GGG" not in syms
    assert "DDD" not in syms


# --- 4. growth_focus ---------------------------------------------------------

def test_growth_focus_keeps_top_tercile_momentum(patched_universe, monkeypatch):
    _spy_dividends(monkeypatch)
    result = screen_stocks({"growth_focus": True, "max_results": 10})
    syms = _symbols(result)

    # CCC (0.25) and DDD (0.22) are the highest momentum names → included.
    assert "CCC" in syms
    assert "DDD" in syms
    # AAA (0.05) and GGG (0.02) are low momentum → excluded.
    assert "AAA" not in syms
    assert "GGG" not in syms


# --- 5. Coverage gate --------------------------------------------------------

def test_tier3_minimal_symbol_never_appears(patched_universe, monkeypatch):
    # FFF would match a low-vol screen on its raw numbers, but is tier_3_minimal.
    _spy_dividends(monkeypatch)
    result = screen_stocks({"risk_level": "low", "max_results": 10})
    assert "FFF" not in _symbols(result)


# --- 6. No-verdict invariant -------------------------------------------------

_FORBIDDEN_KEYS = {"signal", "verdict", "recommendation", "action", "buy", "sell", "rating"}


def test_no_verdict_fields_anywhere(patched_universe, monkeypatch):
    yields = {"AAA": 5.0, "GGG": 4.0}

    def fake_dividends(symbol, last_close=None):
        y = yields.get(str(symbol).upper())
        return {"yield_pct": y} if y is not None else {}

    _spy_dividends(monkeypatch, side_effect=fake_dividends)

    for crit in (
        {"risk_level": "low"},
        {"risk_level": "high"},
        {"valuation_pref": "cheap"},
        {"growth_focus": True},
        {"dividend_focus": True},
    ):
        result = screen_stocks({**crit, "max_results": 10})
        # Top-level dict has no verdict-like key.
        assert _FORBIDDEN_KEYS.isdisjoint(result.keys())
        for cand in result["candidates"]:
            assert _FORBIDDEN_KEYS.isdisjoint(cand.keys())
            assert _FORBIDDEN_KEYS.isdisjoint(cand["evidence"].keys())


# --- 7. Empty / impossible criteria -----------------------------------------

def test_no_criteria_returns_empty_with_note(patched_universe, monkeypatch):
    _spy_dividends(monkeypatch)
    result = screen_stocks({})
    assert result["candidates"] == []
    assert result["note"]
    assert "criterion" in result["note"].lower()
    assert result["universe_size"] == len(_ROWS)


def test_impossible_criteria_returns_empty_no_fabrication(patched_universe, monkeypatch):
    # Require low risk AND cheap AND growth simultaneously — no single name
    # satisfies all three given the fixture, so candidates must be empty.
    _spy_dividends(monkeypatch)
    result = screen_stocks(
        {"risk_level": "low", "valuation_pref": "cheap", "growth_focus": True, "max_results": 10}
    )
    assert result["candidates"] == []
    assert result["note"]
    assert "no names" in result["note"].lower()


def test_empty_universe_returns_honest_note(monkeypatch):
    monkeypatch.setattr(screener_mod, "_universe_latest", lambda: pd.DataFrame())
    result = screen_stocks({"risk_level": "low"})
    assert result["candidates"] == []
    assert result["universe_size"] == 0
    assert "no universe data" in result["note"].lower()


# --- 8. max_results respected ------------------------------------------------

def test_max_results_caps_candidates(patched_universe, monkeypatch):
    _spy_dividends(monkeypatch)
    # growth_focus matches multiple names; cap to 1.
    result = screen_stocks({"growth_focus": True, "max_results": 1})
    assert len(result["candidates"]) <= 1


# --- helpers -----------------------------------------------------------------

def _spy_dividends(monkeypatch, side_effect=None):
    """Patch screener._dividends with a Mock so call_count is observable.

    Default side_effect returns {} (no dividend data); pass a callable to control
    per-symbol yields.
    """
    from unittest.mock import Mock

    if side_effect is None:
        mock = Mock(return_value={})
    else:
        mock = Mock(side_effect=side_effect)
    monkeypatch.setattr(screener_mod, "_dividends", mock)
    return mock
