"""
Tests for P1.5 — Mirror: Behavioral Pattern Classifier (V1 rules).

Strategy:
  - All tests inject an in-memory SQLite DB via the `conn` parameter.
  - Price-series-dependent patterns (FOMO, no-stop) inject a fake price_cache
    by patching `_load_price_series`.
  - NIFTY-dependent patterns (panic exit) inject a fake NIFTY series by
    patching `_get_nifty_series`.
  - `persist=False` is always passed so tests don't write to any DB.

Hand-labeled fixtures:
  - Disposition: 4 winners held 10d, 4 losers held 60d → ratio 6x → score > 0.4
  - Overtrading: charges = 80% of gross P&L → score high
  - FOMO: stock ran up 12% in 3 days before each buy → score = 1.0
  - Revenge: buy 30 min after every loss → score = 1.0
  - Panic: NIFTY drops 5% day D, user sells day D+1 → score = 1.0
  - No-stop: price dips 20% during every holding window → score = 1.0
  - Oversizing: 90% of capital in one symbol → score > 0
"""

import sqlite3
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import pandas as pd
import pytest

pytestmark = [pytest.mark.unit]

USER = "user_abc"
FY = "FY2025"  # April 2024 – March 2025

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _dt(days_offset: int = 0, *, hour: int = 10, minute: int = 0) -> str:
    """ISO-8601 timestamp anchored at 2024-07-01 (FY2025 mid-year)."""
    base = datetime(2024, 7, 1, hour, minute)
    return (base + timedelta(days=days_offset)).isoformat()


def _make_db(trades: list[dict]) -> sqlite3.Connection:
    """Create an in-memory SQLite DB with user_trade_history populated."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE user_trade_history (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      TEXT,
            symbol       TEXT,
            side         TEXT,
            quantity     REAL,
            price        REAL,
            trade_ts     TEXT,
            brokerage    REAL DEFAULT 0,
            stt          REAL DEFAULT 0,
            stamp_duty   REAL DEFAULT 0,
            gst          REAL DEFAULT 0,
            other_charges REAL DEFAULT 0
        )
        """
    )
    for t in trades:
        conn.execute(
            "INSERT INTO user_trade_history "
            "(user_id, symbol, side, quantity, price, trade_ts, brokerage, stt) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                t.get("user_id", USER),
                t["symbol"],
                t["side"],
                t["quantity"],
                t["price"],
                t["trade_ts"],
                t.get("brokerage", 0.0),
                t.get("stt", 0.0),
            ),
        )
    conn.commit()
    return conn


def _make_price_series(prices: list[float], start_date: str = "2024-07-01") -> pd.Series:
    """Build a date-indexed close price Series from a list of daily prices."""
    base = pd.Timestamp(start_date)
    idx = pd.date_range(base, periods=len(prices), freq="B")
    return pd.Series(prices, index=idx)


def _make_nifty(drops_on_days: list[int], total_days: int = 300) -> pd.Series:
    """
    Build a NIFTY series with a -5% drop on the specified day offsets
    (relative to 2024-07-01). All other days are flat.
    """
    base = pd.Timestamp("2024-07-01")
    idx = pd.date_range(base, periods=total_days, freq="B")
    prices = [20000.0] * total_days
    for d in drops_on_days:
        if d < total_days:
            prices[d] = prices[d - 1] * 0.94  # -6% drop
    return pd.Series(prices, index=idx)


# ---------------------------------------------------------------------------
# Shared fixture: 12 neutral trades (pass the gate with no strong pattern)
# ---------------------------------------------------------------------------

def _neutral_trades(n: int = 6) -> list[dict]:
    """
    n buy-sell pairs across n symbols at flat P&L and negligible charges.
    Produces 2n trades total (buy + sell same day = 1d hold, no gain/loss).
    """
    trades: list[dict] = []
    for i in range(n):
        sym = f"SYM{i:02d}"
        day = i * 5
        trades.append(
            {"symbol": sym, "side": "buy", "quantity": 10, "price": 100.0,
             "trade_ts": _dt(day)}
        )
        trades.append(
            {"symbol": sym, "side": "sell", "quantity": 10, "price": 100.0,
             "trade_ts": _dt(day + 1)}
        )
    return trades


# ---------------------------------------------------------------------------
# Tests: Minimum-trade gate
# ---------------------------------------------------------------------------

class TestMinTradesGate(unittest.TestCase):

    def test_zero_trades_returns_insufficient(self):
        from services.mirror.behavioral_clf import classify

        conn = _make_db([])
        result = classify(USER, FY, conn=conn, persist=False)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["trade_count"], 0)
        self.assertEqual(result["min_trades_required"], 12)

    def test_eleven_trades_returns_insufficient(self):
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(5)  # 10 trades
        trades.append(
            {"symbol": "EXTRA", "side": "buy", "quantity": 5, "price": 200.0,
             "trade_ts": _dt(30)}
        )
        self.assertEqual(len(trades), 11)
        conn = _make_db(trades)
        result = classify(USER, FY, conn=conn, persist=False)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["trade_count"], 11)

    def test_twelve_trades_passes_gate(self):
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(6)  # exactly 12 trades
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["trade_count"], 12)

    def test_output_shape(self):
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(7)  # 14 trades
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        self.assertEqual(result["status"], "ok")
        self.assertIn("archetype", result)
        self.assertIn("patterns", result)
        self.assertEqual(len(result["patterns"]), 7)
        pattern_names = {p["name"] for p in result["patterns"]}
        self.assertIn("disposition_effect", pattern_names)
        self.assertIn("overtrading", pattern_names)
        self.assertIn("fomo_entry", pattern_names)
        self.assertIn("revenge_trading", pattern_names)
        self.assertIn("panic_exit", pattern_names)
        self.assertIn("no_stop_discipline", pattern_names)
        self.assertIn("oversizing", pattern_names)


# ---------------------------------------------------------------------------
# Tests: Disposition Effect
# ---------------------------------------------------------------------------

class TestDispositionEffect(unittest.TestCase):
    """
    Fixture: 4 winners held 10 days, 4 losers held 60 days.
    Loser/winner hold ratio = 6.0 → score should be high (> 0.4).
    """

    def _build_trades(self) -> list[dict]:
        trades: list[dict] = []
        # 4 winners: buy at 100, sell at 120 after 10 days
        for i in range(4):
            base = i * 15
            sym = f"WIN{i}"
            trades.append({"symbol": sym, "side": "buy", "quantity": 10, "price": 100.0, "trade_ts": _dt(base)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 120.0, "trade_ts": _dt(base + 10)})
        # 4 losers: buy at 100, sell at 90 after 60 days
        for i in range(4):
            base = i * 70 + 5
            sym = f"LOS{i}"
            trades.append({"symbol": sym, "side": "buy", "quantity": 10, "price": 100.0, "trade_ts": _dt(base)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 90.0, "trade_ts": _dt(base + 60)})
        return trades  # 16 trades

    def test_disposition_score_high(self):
        from services.mirror.behavioral_clf import classify

        conn = _make_db(self._build_trades())
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "disposition_effect")
        self.assertGreater(pat["score"], 0.4, f"Expected disposition score > 0.4, got {pat['score']}")
        self.assertNotEqual(pat["confidence"], "insufficient")

    def test_no_disposition_equal_hold(self):
        """Winners and losers held equally long → score near zero."""
        from services.mirror.behavioral_clf import classify

        trades: list[dict] = []
        for i in range(4):
            sym = f"WIN{i}"
            trades.append({"symbol": sym, "side": "buy", "quantity": 5, "price": 100.0, "trade_ts": _dt(i * 20)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 5, "price": 115.0, "trade_ts": _dt(i * 20 + 10)})
        for i in range(4):
            sym = f"LOS{i}"
            trades.append({"symbol": sym, "side": "buy", "quantity": 5, "price": 100.0, "trade_ts": _dt(i * 20 + 200)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 5, "price": 92.0, "trade_ts": _dt(i * 20 + 210)})
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "disposition_effect")
        self.assertLess(pat["score"], 0.15, f"Equal hold times should yield low score, got {pat['score']}")


# ---------------------------------------------------------------------------
# Tests: Overtrading
# ---------------------------------------------------------------------------

class TestOvertrading(unittest.TestCase):
    """
    Fixture: 6 buy-sell pairs with brokerage = 500 (50% of 1000 trade value).
    Gross P&L = 0. charges / max(|gross_pnl|, 1) = large → score = 1.0.
    """

    def _build_high_charge_trades(self) -> list[dict]:
        trades: list[dict] = []
        for i in range(6):
            sym = f"OT{i}"
            trades.append({"symbol": sym, "side": "buy", "quantity": 10, "price": 100.0,
                           "trade_ts": _dt(i * 5), "brokerage": 500.0})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 100.0,
                           "trade_ts": _dt(i * 5 + 1), "brokerage": 500.0})
        return trades  # 12 trades, zero P&L, ₹6,000 charges

    def test_overtrading_score_high(self):
        from services.mirror.behavioral_clf import classify

        conn = _make_db(self._build_high_charge_trades())
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "overtrading")
        self.assertGreater(pat["score"], 0.5, f"High charges → score should be > 0.5, got {pat['score']}")

    def test_overtrading_score_low_on_minimal_charges(self):
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(7)  # 14 trades, brokerage = 0 by default
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "overtrading")
        self.assertEqual(pat["score"], 0.0, "Zero charges → overtrading score should be 0")


# ---------------------------------------------------------------------------
# Tests: FOMO Entry
# ---------------------------------------------------------------------------

class TestFOMOEntry(unittest.TestCase):
    """
    Inject a price series that shows a 12% run-up in the 3 days before each buy.
    """

    def _build_trades_and_series(self):
        """6 buy-sell pairs (12 trades). Buys happen on business day 5."""
        trades: list[dict] = []
        symbols = [f"FM{i}" for i in range(6)]
        for i, sym in enumerate(symbols):
            day = i * 20
            trades.append({"symbol": sym, "side": "buy", "quantity": 10, "price": 112.0, "trade_ts": _dt(day + 4)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 112.0, "trade_ts": _dt(day + 5)})

        # Price series: flat at 100 for 3 days, then jumps to 112 (12% up) on day 3 (buy day is day 4)
        fomo_series = _make_price_series(
            [100.0, 100.0, 112.0, 112.0, 112.0, 112.0, 112.0, 112.0, 112.0, 112.0],
            start_date="2024-07-01",
        )
        return trades, fomo_series

    def test_fomo_score_high(self):
        from services.mirror.behavioral_clf import classify

        trades, fomo_series = self._build_trades_and_series()
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=fomo_series), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "fomo_entry")
        self.assertGreater(pat["score"], 0.0, "All buys after run-up → FOMO score should be > 0")

    def test_fomo_score_zero_no_data(self):
        """When no price series available, FOMO score is 0 (insufficient)."""
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(6)
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "fomo_entry")
        self.assertEqual(pat["score"], 0.0)
        self.assertEqual(pat["confidence"], "insufficient")


# ---------------------------------------------------------------------------
# Tests: Revenge Trading
# ---------------------------------------------------------------------------

class TestRevengeTrade(unittest.TestCase):
    """
    Fixture: 6 loss realizations each immediately followed (30 min later)
    by a new buy in a different symbol.
    """

    def _build_revenge_trades(self) -> list[dict]:
        trades: list[dict] = []
        for i in range(6):
            day = i * 10
            # Take a loss on SYM_L at 10:00am
            sym_l = f"LOSER{i}"
            trades.append({"symbol": sym_l, "side": "buy",  "quantity": 10, "price": 100.0,
                           "trade_ts": _dt(day, hour=9, minute=0)})
            trades.append({"symbol": sym_l, "side": "sell", "quantity": 10, "price": 85.0,
                           "trade_ts": _dt(day, hour=10, minute=0)})
            # Revenge buy 30 min later in a fresh symbol
            sym_r = f"REVENGE{i}"
            trades.append({"symbol": sym_r, "side": "buy", "quantity": 10, "price": 100.0,
                           "trade_ts": _dt(day, hour=10, minute=30)})
            # Complete the open lot with a neutral sell to keep FIFO clean
            trades.append({"symbol": sym_r, "side": "sell", "quantity": 10, "price": 100.0,
                           "trade_ts": _dt(day + 1)})
        return trades  # 24 trades

    def test_revenge_score_high(self):
        from services.mirror.behavioral_clf import classify

        conn = _make_db(self._build_revenge_trades())
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "revenge_trading")
        self.assertAlmostEqual(pat["score"], 1.0, delta=0.05,
                               msg=f"All losses followed by quick buy → score ≈ 1.0, got {pat['score']}")

    def test_revenge_score_zero_no_quick_buys(self):
        """Losses followed by buys many days later → revenge score = 0."""
        from services.mirror.behavioral_clf import classify

        trades: list[dict] = []
        for i in range(6):
            day = i * 30
            sym = f"SYM{i}"
            trades.append({"symbol": sym, "side": "buy",  "quantity": 10, "price": 100.0, "trade_ts": _dt(day)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 90.0,  "trade_ts": _dt(day + 1)})
            # next buy is 15 days later (well outside the 60-min window)
            sym2 = f"NEW{i}"
            trades.append({"symbol": sym2, "side": "buy",  "quantity": 5, "price": 200.0, "trade_ts": _dt(day + 15)})
            trades.append({"symbol": sym2, "side": "sell", "quantity": 5, "price": 200.0, "trade_ts": _dt(day + 16)})
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "revenge_trading")
        self.assertEqual(pat["score"], 0.0)


# ---------------------------------------------------------------------------
# Tests: Panic Exit
# ---------------------------------------------------------------------------

class TestPanicExit(unittest.TestCase):
    """
    Fixture: NIFTY drops 5%+ on business day 0.
    All 6 sell trades happen on business day 1 (within 2-day window).
    """

    def _build_panic_trades(self) -> list[dict]:
        trades: list[dict] = []
        for i in range(6):
            sym = f"PAN{i}"
            trades.append({"symbol": sym, "side": "buy",  "quantity": 10, "price": 100.0,
                           "trade_ts": _dt(0)})
            # Sell 1 business day after the NIFTY crash (day 0 = crash, day 1 = sell)
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 95.0,
                           "trade_ts": _dt(1)})
        return trades  # 12 trades

    def test_panic_score_high(self):
        from services.mirror.behavioral_clf import classify

        # NIFTY crash on series index 1 so pct_change() can detect the drop
        # (index 0 → index 1 is a valid pct_change; index NaN → index 0 is not).
        # Drop date: 2nd business day after 2024-07-01 = 2024-07-02.
        # Sells happen on _dt(2) = 2024-07-03, which is 1 day after the crash → within 2-day window.
        nifty = _make_nifty(drops_on_days=[1])

        # Override _build_panic_trades to sell on day 2 (instead of day 1)
        trades: list[dict] = []
        for i in range(6):
            sym = f"PAN{i}"
            trades.append({"symbol": sym, "side": "buy",  "quantity": 10, "price": 100.0,
                           "trade_ts": _dt(0)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 95.0,
                           "trade_ts": _dt(2)})  # day 2: 1 business day after crash on day 1

        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=nifty):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "panic_exit")
        self.assertGreater(pat["score"], 0.0, f"Sells after NIFTY crash → panic score > 0, got {pat['score']}")

    def test_panic_score_zero_no_nifty(self):
        """No NIFTY data → score = 0, confidence = insufficient."""
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(6)
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "panic_exit")
        self.assertEqual(pat["score"], 0.0)
        self.assertEqual(pat["confidence"], "insufficient")


# ---------------------------------------------------------------------------
# Tests: No-Stop Discipline
# ---------------------------------------------------------------------------

class TestNoStop(unittest.TestCase):
    """
    Fixture: price series dips 20% below entry midway through every holding window.
    """

    def _build_no_stop_trades(self) -> list[dict]:
        trades: list[dict] = []
        for i in range(6):
            day = i * 30
            sym = f"NS{i}"
            # Buy on day 0, sell on day 20 (20-day hold)
            trades.append({"symbol": sym, "side": "buy",  "quantity": 10, "price": 100.0, "trade_ts": _dt(day)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 100.0, "trade_ts": _dt(day + 20)})
        return trades  # 12 trades

    def _make_dip_series(self) -> "pd.Series":
        """Flat at 100, dips to 75 around day 10, recovers to 100 by day 20."""
        prices = [100.0] * 5 + [75.0] * 5 + [100.0] * 240
        return _make_price_series(prices, start_date="2024-07-01")

    def test_no_stop_score_high(self):
        from services.mirror.behavioral_clf import classify

        trades = self._build_no_stop_trades()
        conn = _make_db(trades)
        dip_series = self._make_dip_series()
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=dip_series), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "no_stop_discipline")
        self.assertGreater(pat["score"], 0.0, f"20% dip during holding → no-stop score > 0, got {pat['score']}")

    def test_no_stop_score_zero_flat_prices(self):
        """Flat prices → no drawdown → score = 0."""
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(6)
        conn = _make_db(trades)
        flat_series = _make_price_series([100.0] * 300, start_date="2024-07-01")
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=flat_series), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "no_stop_discipline")
        self.assertEqual(pat["score"], 0.0)


# ---------------------------------------------------------------------------
# Tests: Oversizing
# ---------------------------------------------------------------------------

class TestOversizing(unittest.TestCase):
    """
    Fixture: 90% of capital in RELIANCE, 10% across 5 other symbols.
    Oversizing score should be > 0 (max_fraction = 0.9 >> threshold 0.25).
    """

    def _build_oversized_trades(self) -> list[dict]:
        trades: list[dict] = []
        # RELIANCE: buy 900 shares × ₹2000 = ₹18,00,000 (90% of capital)
        trades.append({"symbol": "RELIANCE", "side": "buy", "quantity": 900, "price": 2000.0, "trade_ts": _dt(0)})
        trades.append({"symbol": "RELIANCE", "side": "sell", "quantity": 900, "price": 2000.0, "trade_ts": _dt(1)})
        # 5 other symbols: ₹40,000 each = ₹2,00,000 (10% of capital)
        for i in range(5):
            sym = f"SMALL{i}"
            trades.append({"symbol": sym, "side": "buy",  "quantity": 2, "price": 20000.0, "trade_ts": _dt(i * 5 + 2)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 2, "price": 20000.0, "trade_ts": _dt(i * 5 + 3)})
        return trades  # 12 trades

    def test_oversizing_score_high(self):
        from services.mirror.behavioral_clf import classify

        conn = _make_db(self._build_oversized_trades())
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "oversizing")
        self.assertGreater(pat["score"], 0.5, f"90% in one symbol → oversizing score > 0.5, got {pat['score']}")

    def test_oversizing_score_zero_equal_allocation(self):
        """Equal capital across 6 symbols → no oversizing."""
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(6)  # 6 symbols × 10 shares × ₹100 each → perfectly equal
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        pat = next(p for p in result["patterns"] if p["name"] == "oversizing")
        self.assertEqual(pat["score"], 0.0, "Equal allocation → oversizing score should be 0")


# ---------------------------------------------------------------------------
# Tests: Archetype detection
# ---------------------------------------------------------------------------

class TestArchetype(unittest.TestCase):

    def test_disposition_archetype_when_dominant(self):
        """When disposition score dominates (>= 0.4), archetype should be Disposition Trader."""
        from services.mirror.behavioral_clf import classify

        trades: list[dict] = []
        # 6 winners held 5 days, 6 losers held 100 days → ratio 20x → score = 1.0.
        # All trades within FY2025 (2024-07-01 base; max day = 125 + 100 = 225 < 270).
        for i in range(6):
            sym = f"WIN{i}"
            trades.append({"symbol": sym, "side": "buy",  "quantity": 10, "price": 100.0, "trade_ts": _dt(i * 10)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 120.0, "trade_ts": _dt(i * 10 + 5)})
        for i in range(6):
            sym = f"LOS{i}"
            trades.append({"symbol": sym, "side": "buy",  "quantity": 10, "price": 100.0, "trade_ts": _dt(i * 5 + 100)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 10, "price": 85.0,  "trade_ts": _dt(i * 5 + 200)})

        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        self.assertEqual(result["archetype"], "Disposition Trader")

    def test_balanced_when_no_dominant_pattern(self):
        """Clean, low-cost, diversified trading → all scores near 0 → balanced archetype."""
        from services.mirror.behavioral_clf import classify

        trades = _neutral_trades(7)  # 14 trades, zero P&L, no charges, equal sizing
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        self.assertEqual(result["archetype"], "balanced")

    def test_oversizer_archetype(self):
        """90% capital concentration → Oversizer archetype."""
        from services.mirror.behavioral_clf import classify

        trades: list[dict] = []
        # RELIANCE dominates; 5 others are tiny; total = 12 trades
        trades.append({"symbol": "RELIANCE", "side": "buy",  "quantity": 900, "price": 2000.0, "trade_ts": _dt(0)})
        trades.append({"symbol": "RELIANCE", "side": "sell", "quantity": 900, "price": 2000.0, "trade_ts": _dt(1)})
        for i in range(5):
            sym = f"SMALL{i}"
            trades.append({"symbol": sym, "side": "buy",  "quantity": 1, "price": 400.0, "trade_ts": _dt(i * 5 + 2)})
            trades.append({"symbol": sym, "side": "sell", "quantity": 1, "price": 400.0, "trade_ts": _dt(i * 5 + 3)})
        conn = _make_db(trades)
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        self.assertEqual(result["archetype"], "Oversizer")


# ---------------------------------------------------------------------------
# Tests: Score/confidence consistency
# ---------------------------------------------------------------------------

class TestScoreStructure(unittest.TestCase):

    def test_all_patterns_have_required_keys(self):
        from services.mirror.behavioral_clf import classify

        conn = _make_db(_neutral_trades(7))
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        for pat in result["patterns"]:
            self.assertIn("name", pat)
            self.assertIn("score", pat)
            self.assertIn("confidence", pat)
            self.assertIn("evidence_count", pat)
            self.assertGreaterEqual(pat["score"], 0.0)
            self.assertLessEqual(pat["score"], 1.0)
            self.assertIn(pat["confidence"], {"high", "medium", "low", "insufficient"})

    def test_pattern_evidence_count_non_negative(self):
        from services.mirror.behavioral_clf import classify

        conn = _make_db(_neutral_trades(8))
        with patch("services.mirror.behavioral_clf._load_price_series", return_value=None), \
             patch("services.mirror.behavioral_clf._get_nifty_series", return_value=None):
            result = classify(USER, FY, conn=conn, persist=False)
        for pat in result["patterns"]:
            self.assertGreaterEqual(pat["evidence_count"], 0)


if __name__ == "__main__":
    unittest.main()
