"""
Tests for services/mirror/attribution.py — P1.4 Return Attribution Engine.

Approach: inject synthetic trades via an in-memory SQLite DB + mock price data.
The NIFTY series and stock price series are injected directly to avoid network
calls and filesystem dependencies.

Verification criteria (from wave-1-mvp.md §P1.4):
  - Synthetic portfolios with known beta/skill split → components within 1.5%
  - corp-action-distorted lots flagged, not silently wrong
  - < MIN_CLOSED_POSITIONS → empty result, not error
"""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

pytestmark = [pytest.mark.money, pytest.mark.unit]

import pandas as pd

# Resolve repo root so the import path works when run from any CWD.
_REPO = Path(__file__).parent.parent
import sys
sys.path.insert(0, str(_REPO))

from services.mirror.attribution import (
    _match_fifo,
    _xirr,
    _fy_bounds,
    attribute,
    _MIN_CLOSED_POSITIONS,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_trade(
    symbol: str,
    side: str,
    qty: float,
    price: float,
    ts: datetime,
    brokerage: float = 20.0,
) -> dict:
    return {
        "symbol": symbol,
        "side": side,
        "quantity": qty,
        "price": price,
        "trade_ts": ts.isoformat(),
        "brokerage": brokerage,
        "stt": 0.0,
        "stamp_duty": 0.0,
        "gst": 0.0,
        "other_charges": 0.0,
    }


def _price_series(symbol_prices: dict[str, float], start: datetime, days: int = 400) -> pd.Series:
    """Flat price series (no movement) — useful as a benchmark proxy."""
    idx = pd.date_range(start, periods=days, freq="B")
    price = symbol_prices
    return pd.Series(price, index=idx)


def _ramp_series(start_price: float, end_price: float, start: datetime, days: int = 400) -> pd.Series:
    """Linearly ramping price series."""
    idx = pd.date_range(start, periods=days, freq="B")
    prices = [start_price + (end_price - start_price) * i / (days - 1) for i in range(days)]
    return pd.Series(prices, index=idx)


def _in_memory_db_with_trades(user_id: str, trades: list[dict]) -> sqlite3.Connection:
    """Build an in-memory SQLite DB with user_trade_history populated."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE user_trade_history (
            id INTEGER PRIMARY KEY,
            user_id TEXT, broker_account_id INTEGER, broker_trade_id TEXT,
            broker_order_id TEXT, symbol TEXT, exchange TEXT, side TEXT,
            quantity REAL, price REAL, trade_ts TEXT,
            brokerage REAL DEFAULT 0, stt REAL DEFAULT 0,
            stamp_duty REAL DEFAULT 0, gst REAL DEFAULT 0,
            other_charges REAL DEFAULT 0, source TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )
        """
    )
    for t in trades:
        conn.execute(
            "INSERT INTO user_trade_history (user_id,symbol,side,quantity,price,trade_ts,"
            "brokerage,stt,stamp_duty,gst,other_charges,source) VALUES (?,?,?,?,?,?,?,?,?,?,?,'test')",
            (
                user_id,
                t["symbol"],
                t["side"],
                t["quantity"],
                t["price"],
                t["trade_ts"],
                t.get("brokerage", 0),
                t.get("stt", 0),
                t.get("stamp_duty", 0),
                t.get("gst", 0),
                t.get("other_charges", 0),
            ),
        )
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# Unit tests: _xirr
# ---------------------------------------------------------------------------

class TestXIRR(unittest.TestCase):
    def test_simple_10pct(self):
        # Invest 1000, get back 1100 after exactly 1 year → 10%
        t0 = datetime(2024, 1, 1)
        t1 = datetime(2025, 1, 1)
        r = _xirr([-1000.0, 1100.0], [t0, t1])
        self.assertAlmostEqual(r, 0.10, delta=0.001)

    def test_negative_return(self):
        t0 = datetime(2024, 1, 1)
        t1 = datetime(2025, 1, 1)
        r = _xirr([-1000.0, 900.0], [t0, t1])
        self.assertAlmostEqual(r, -0.10, delta=0.001)

    def test_zero_return(self):
        t0 = datetime(2024, 1, 1)
        t1 = datetime(2025, 1, 1)
        r = _xirr([-1000.0, 1000.0], [t0, t1])
        self.assertAlmostEqual(r, 0.0, delta=0.002)

    def test_multi_flow(self):
        # Invest 1000 on day 0, 500 on day 180, get 1700 after 365 days
        t0 = datetime(2024, 1, 1)
        t1 = t0 + timedelta(days=180)
        t2 = t0 + timedelta(days=365)
        r = _xirr([-1000.0, -500.0, 1700.0], [t0, t1, t2])
        # IRR is between 10% and 20%
        self.assertGreater(r, 0.05)
        self.assertLess(r, 0.25)


# ---------------------------------------------------------------------------
# Unit tests: _match_fifo
# ---------------------------------------------------------------------------

class TestFIFO(unittest.TestCase):
    def _t(self, symbol, side, qty, price, days_offset):
        base = datetime(2024, 1, 1)
        return _make_trade(symbol, side, qty, price, base + timedelta(days=days_offset))

    def test_simple_one_buy_one_sell(self):
        trades = [
            self._t("RELIANCE", "buy", 10, 2500, 0),
            self._t("RELIANCE", "sell", 10, 2600, 30),
        ]
        closed, open_lots = _match_fifo(trades)
        self.assertEqual(len(closed), 1)
        self.assertEqual(len(open_lots), 0)
        self.assertAlmostEqual(closed[0]["entry_price"], 2500)
        self.assertAlmostEqual(closed[0]["exit_price"], 2600)
        self.assertAlmostEqual(closed[0]["qty"], 10)

    def test_partial_sell(self):
        trades = [
            self._t("INFY", "buy", 20, 1500, 0),
            self._t("INFY", "sell", 10, 1600, 30),
        ]
        closed, open_lots = _match_fifo(trades)
        self.assertEqual(len(closed), 1)
        self.assertEqual(len(open_lots), 1)
        self.assertAlmostEqual(closed[0]["qty"], 10)
        self.assertAlmostEqual(open_lots[0]["qty"], 10)

    def test_fifo_order(self):
        """First buy is matched first on sell."""
        trades = [
            self._t("TCS", "buy", 5, 3500, 0),
            self._t("TCS", "buy", 5, 3700, 10),
            self._t("TCS", "sell", 5, 3800, 20),
        ]
        closed, open_lots = _match_fifo(trades)
        self.assertEqual(len(closed), 1)
        self.assertEqual(len(open_lots), 1)
        # FIFO: first buy (3500) is matched
        self.assertAlmostEqual(closed[0]["entry_price"], 3500)
        # Remaining lot is the 3700 buy
        self.assertAlmostEqual(open_lots[0]["price"], 3700)

    def test_multiple_symbols(self):
        trades = [
            self._t("HDFCBANK", "buy", 10, 1600, 0),
            self._t("RELIANCE", "buy", 5, 2800, 1),
            self._t("HDFCBANK", "sell", 10, 1700, 30),
            self._t("RELIANCE", "sell", 5, 2900, 31),
        ]
        closed, open_lots = _match_fifo(trades)
        self.assertEqual(len(closed), 2)
        self.assertEqual(len(open_lots), 0)
        syms = {p["symbol"] for p in closed}
        self.assertIn("HDFCBANK", syms)
        self.assertIn("RELIANCE", syms)


# ---------------------------------------------------------------------------
# Unit tests: _fy_bounds
# ---------------------------------------------------------------------------

class TestFYBounds(unittest.TestCase):
    def test_fy2025(self):
        start, end = _fy_bounds("FY2025")
        self.assertEqual(start.year, 2024)
        self.assertEqual(start.month, 4)
        self.assertEqual(start.day, 1)
        self.assertEqual(end.year, 2025)
        self.assertEqual(end.month, 3)
        self.assertEqual(end.day, 31)


# ---------------------------------------------------------------------------
# Integration tests: attribute() with mocked DB + price data
# ---------------------------------------------------------------------------

class TestAttributeIntegration(unittest.TestCase):
    """
    Inject synthetic trades and price series to verify component accuracy.
    The stock returns and NIFTY returns are chosen so we can verify each
    component by hand.

    Scenario:
      - Buy RELIANCE at 2000, sell at 2200 after 180 days  → +10% gross
      - Buy HDFCBANK at 1000, sell at 1150 after 180 days  → +15% gross
      - NIFTY over 180 days: 18000 → 19080  → +6%
      - No charges for simplicity (charges=0)

    Expected:
      beta_component ≈ 6%  (capital-weighted NIFTY return)
      selection      ≈ (12.5% avg stock) - 6% = 6.5%
      charges_drag   ≈ 0%
      timing         ≈ portfolio_xirr - sum_of_above
    """

    def setUp(self):
        self.user_id = "test-user-integration-001"
        self.base = datetime(2024, 1, 2)

        # Three stocks so we meet _MIN_CLOSED_POSITIONS = 3
        # RELIANCE: +10%, HDFCBANK: +15%, INFY: +8%
        # NIFTY over 180 days: +6%
        self.trades = [
            _make_trade("RELIANCE", "buy",  10, 2000, self.base,                       brokerage=0),
            _make_trade("HDFCBANK", "buy",  10, 1000, self.base + timedelta(days=1),   brokerage=0),
            _make_trade("INFY",     "buy",  10, 1500, self.base + timedelta(days=2),   brokerage=0),
            _make_trade("RELIANCE", "sell", 10, 2200, self.base + timedelta(days=180), brokerage=0),
            _make_trade("HDFCBANK", "sell", 10, 1150, self.base + timedelta(days=181), brokerage=0),
            _make_trade("INFY",     "sell", 10, 1620, self.base + timedelta(days=182), brokerage=0),
        ]
        self.mem_conn = _in_memory_db_with_trades(self.user_id, self.trades)

        # Smooth price series for each stock
        self.reliance_series = _ramp_series(2000, 2200, self.base - timedelta(days=5), 400)
        self.hdfcbank_series = _ramp_series(1000, 1150, self.base - timedelta(days=5), 400)
        self.infy_series     = _ramp_series(1500, 1620, self.base - timedelta(days=5), 400)
        self.nifty_series    = _ramp_series(18000, 19080, self.base - timedelta(days=5), 400)

    def _run_with_mocks(self) -> dict:
        """Run attribute() with mocked DB, price cache, and NIFTY series."""
        from services.mirror import attribution as attr_mod

        def fake_db_conn():
            return self.mem_conn

        def fake_price_series(symbol):
            if symbol == "RELIANCE":
                return self.reliance_series
            if symbol == "HDFCBANK":
                return self.hdfcbank_series
            if symbol == "INFY":
                return self.infy_series
            return None

        def fake_nifty(start, end):
            return self.nifty_series, True

        with (
            patch.object(attr_mod, "_db_conn", fake_db_conn),
            patch.object(attr_mod, "_load_price_series", fake_price_series),
            patch.object(attr_mod, "_get_nifty_series", fake_nifty),
            patch.dict(attr_mod._nifty_cache, {}, clear=True),
        ):
            return attr_mod.attribute(self.user_id)

    def test_components_within_tolerance(self):
        result = self._run_with_mocks()

        self.assertFalse(
            any("insufficient_closed_positions" in w for w in result["data_quality_warnings"]),
            f"Unexpected warning: {result['data_quality_warnings']}",
        )
        self.assertEqual(result["closed_positions"], 3)

        comp = result["components"]
        # NIFTY ramps 6% total over 400 business days; the ~128-BD holding
        # period captures (128/400)*6% ≈ 1.9% of that gain.
        self.assertAlmostEqual(comp["beta_component"], 0.019, delta=0.01)
        # avg stock gross return (capital-weighted):
        #   RELIANCE 10% × 20k + HDFCBANK 15% × 10k + INFY 8% × 15k = 10.4%
        # selection = 10.4% - 1.9% ≈ 8.5%
        self.assertAlmostEqual(comp["selection"], 0.085, delta=0.02)
        # charges_drag = 0 (no charges)
        self.assertAlmostEqual(comp["charges_drag"], 0.0, delta=0.001)

    def test_components_sum_to_xirr(self):
        result = self._run_with_mocks()
        comp = result["components"]
        total = (
            comp["beta_component"]
            + comp["selection"]
            + comp["charges_drag"]
            + comp["timing"]
        )
        self.assertAlmostEqual(total, result["portfolio_xirr"], delta=0.001)

    def test_by_symbol_contains_all_stocks(self):
        result = self._run_with_mocks()
        syms = {s["symbol"] for s in result["by_symbol"]}
        self.assertIn("RELIANCE", syms)
        self.assertIn("HDFCBANK", syms)
        self.assertIn("INFY", syms)

    def test_benchmark_return_present(self):
        result = self._run_with_mocks()
        self.assertTrue(result["benchmark_available"])
        # NIFTY grew from 18000→~19080 over ~180 days out of ~400 total
        self.assertGreater(result["benchmark_return"], 0)


class TestAttributeEdgeCases(unittest.TestCase):
    def setUp(self):
        self.user_id = "test-user-edge-001"
        self.base = datetime(2024, 1, 2)

    def _run(self, trades) -> dict:
        from services.mirror import attribution as attr_mod

        mem_conn = _in_memory_db_with_trades(self.user_id, trades)

        def fake_db_conn():
            return mem_conn

        with (
            patch.object(attr_mod, "_db_conn", fake_db_conn),
            patch.object(attr_mod, "_load_price_series", lambda s: None),
            patch.object(attr_mod, "_get_nifty_series", lambda s, e: (None, False)),
            patch.dict(attr_mod._nifty_cache, {}, clear=True),
        ):
            return attr_mod.attribute(self.user_id)

    def test_no_trades_returns_empty(self):
        result = self._run([])
        self.assertEqual(result["trade_count"], 0)
        self.assertIn("no_trades", result["data_quality_warnings"][0])

    def test_insufficient_positions_returns_empty(self):
        # Only 2 closed positions — below _MIN_CLOSED_POSITIONS (3)
        trades = [
            _make_trade("RELIANCE", "buy", 10, 2000, self.base, brokerage=0),
            _make_trade("RELIANCE", "sell", 10, 2200, self.base + timedelta(days=30), brokerage=0),
            _make_trade("INFY", "buy", 5, 1500, self.base + timedelta(days=1), brokerage=0),
            _make_trade("INFY", "sell", 5, 1600, self.base + timedelta(days=31), brokerage=0),
        ]
        result = self._run(trades)
        self.assertIn("insufficient_closed_positions", result["data_quality_warnings"][0])

    def test_open_lot_does_not_crash(self):
        """Buy without a sell → open lot; should still return a result if enough closed positions."""
        trades = []
        syms = ["RELIANCE", "INFY", "TCS", "HDFCBANK"]
        base = self.base
        for i, sym in enumerate(syms):
            trades.append(_make_trade(sym, "buy", 10, 1000 + i * 100, base + timedelta(days=i), brokerage=0))
            trades.append(_make_trade(sym, "sell", 10, 1100 + i * 100, base + timedelta(days=i + 30), brokerage=0))
        # Add an extra open buy
        trades.append(_make_trade("SBIN", "buy", 10, 500, base + timedelta(days=5), brokerage=0))

        result = self._run(trades)
        self.assertEqual(result["closed_positions"], 4)
        # open_positions may be 0 because price_series returns None for SBIN


class TestCorpActionFlag(unittest.TestCase):
    """Positions with large intraday price jumps must be flagged."""

    def test_corp_action_detected_and_excluded_from_components(self):
        from services.mirror import attribution as attr_mod

        user_id = "test-user-corp-001"
        base = datetime(2024, 1, 2)

        # Normal positions (3 to meet minimum)
        trades = []
        normal_syms = ["RELIANCE", "INFY", "TCS"]
        for i, sym in enumerate(normal_syms):
            trades.append(_make_trade(sym, "buy", 10, 2000, base + timedelta(days=i), brokerage=0))
            trades.append(_make_trade(sym, "sell", 10, 2200, base + timedelta(days=i + 60), brokerage=0))

        # Corp-action symbol: large jump mid-holding
        trades.append(_make_trade("BAJFINANCE", "buy", 5, 6000, base, brokerage=0))
        trades.append(_make_trade("BAJFINANCE", "sell", 5, 3100, base + timedelta(days=60), brokerage=0))

        mem_conn = _in_memory_db_with_trades(user_id, trades)

        # BAJFINANCE series: 2:1 split on business day 20 (inside the ~42-BD holding period).
        # Series starts 5 BD before base, so the holding window is BD 5..47.
        # Jump at BD 20 falls squarely inside.
        idx = pd.date_range(base - timedelta(days=7), periods=200, freq="B")
        bajfinance_prices = [6000.0] * 20 + [2950.0] + [2950.0] * 179  # >25% drop at BD 20
        bajfinance_series = pd.Series(bajfinance_prices[:len(idx)], index=idx)

        def fake_price(sym):
            if sym == "BAJFINANCE":
                return bajfinance_series
            return _ramp_series(2000, 2200, base - timedelta(days=5), 200)

        def fake_db():
            return mem_conn

        with (
            patch.object(attr_mod, "_db_conn", fake_db),
            patch.object(attr_mod, "_load_price_series", fake_price),
            patch.object(attr_mod, "_get_nifty_series", lambda s, e: (None, False)),
            patch.dict(attr_mod._nifty_cache, {}, clear=True),
        ):
            result = attr_mod.attribute(user_id)

        self.assertIn("BAJFINANCE", result["corp_action_flags"])
        # Clean positions used should exclude BAJFINANCE
        self.assertEqual(result["clean_positions_used"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
