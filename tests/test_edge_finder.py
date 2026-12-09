"""
Tests for services/mirror/edge_finder.py (P1.6).

Strategy
--------
* All tests inject an in-memory SQLite DB (conn= parameter) — no filesystem I/O.
* Synthetic trade logs are built with a known planted edge so we can assert it
  is recovered, and a null segment so we can assert FDR suppresses noise.
* Helper fixtures are date-anchored at 2024-07-01 (FY2025 mid-year) so all
  trades fall within the FY2025 window.

Tests
-----
TestMinPositionsGate  — < MIN_CLOSED_POSITIONS → insufficient_data
TestHoldingPeriodEdge — planted "short" holding edge is discovered, "long" neutral is not
TestDowEdge           — planted Monday-buy edge recovered; other days neutral
TestSectorEdge        — planted Technology-sector edge recovered
TestFdrCorrection     — noise columns don't leak through BH correction
TestOutputShape       — result keys and types are always present
TestInsufficientPerSegment — < MIN_SEGMENT_TRADES in segment → no p-value, no CI
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

pytestmark = [pytest.mark.unit]

from services.mirror.edge_finder import (
    _MIN_CLOSED_POSITIONS,
    _MIN_SEGMENT_TRADES,
    _FDR_ALPHA,
    find_edges,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BASE = datetime(2024, 4, 1)  # FY2025 start (also a Monday)


def _dt(days: int, *, hour: int = 10, minute: int = 0) -> str:
    """ISO timestamp offset from the base date."""
    return (_BASE + timedelta(days=days, hours=hour, minutes=minute)).isoformat()


def _make_db(trades: list[dict]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE user_trade_history (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id       TEXT NOT NULL,
            symbol        TEXT NOT NULL,
            side          TEXT NOT NULL,
            quantity      REAL NOT NULL,
            price         REAL NOT NULL,
            trade_ts      TEXT NOT NULL,
            brokerage     REAL DEFAULT 0,
            stt           REAL DEFAULT 0,
            stamp_duty    REAL DEFAULT 0,
            gst           REAL DEFAULT 0,
            other_charges REAL DEFAULT 0
        )
    """)
    for t in trades:
        conn.execute(
            "INSERT INTO user_trade_history "
            "(user_id, symbol, side, quantity, price, trade_ts) VALUES (?,?,?,?,?,?)",
            (
                t["user_id"],
                t["symbol"],
                t["side"],
                t["quantity"],
                t["price"],
                t["trade_ts"],
            ),
        )
    conn.commit()
    return conn


def _buy(user_id: str, symbol: str, day: int, price: float = 100.0) -> dict:
    return {
        "user_id": user_id, "symbol": symbol, "side": "buy",
        "quantity": 10, "price": price, "trade_ts": _dt(day),
    }


def _sell(user_id: str, symbol: str, day: int, price: float = 100.0) -> dict:
    return {
        "user_id": user_id, "symbol": symbol, "side": "sell",
        "quantity": 10, "price": price, "trade_ts": _dt(day),
    }


def _pair(user_id: str, symbol: str, buy_day: int, sell_day: int,
          buy_price: float = 100.0, sell_price: float = 100.0) -> list[dict]:
    return [
        _buy(user_id, symbol, buy_day, buy_price),
        _sell(user_id, symbol, sell_day, sell_price),
    ]


UID = "user-123"
FY = "FY2025"


# ---------------------------------------------------------------------------
# Enough trades for basic shape — 12 pairs, all flat (zero return)
# ---------------------------------------------------------------------------

def _neutral_pairs(n: int = _MIN_CLOSED_POSITIONS) -> list[dict]:
    """n pairs of buy-sell on different symbols with zero return."""
    trades: list[dict] = []
    for i in range(n):
        sym = f"SYM{i:03d}"
        trades += _pair(UID, sym, buy_day=i * 3, sell_day=i * 3 + 1,
                        buy_price=100.0, sell_price=100.0)
    return trades


# ---------------------------------------------------------------------------
# TestMinPositionsGate
# ---------------------------------------------------------------------------

class TestMinPositionsGate:
    def test_zero_trades_returns_insufficient(self):
        conn = _make_db([])
        result = find_edges(UID, FY, conn=conn)
        assert result["status"] == "insufficient_data"

    def test_eleven_closed_positions_insufficient(self):
        trades = _neutral_pairs(n=_MIN_CLOSED_POSITIONS - 1)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        assert result["status"] == "insufficient_data"
        assert result["closed_position_count"] == _MIN_CLOSED_POSITIONS - 1

    def test_twelve_closed_positions_pass(self):
        trades = _neutral_pairs(n=_MIN_CLOSED_POSITIONS)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        assert result["status"] == "ok"

    def test_insufficient_data_has_count_key(self):
        conn = _make_db([])
        result = find_edges(UID, FY, conn=conn)
        assert "closed_position_count" in result
        assert result["closed_position_count"] == 0


# ---------------------------------------------------------------------------
# TestHoldingPeriodEdge
# ---------------------------------------------------------------------------

class TestHoldingPeriodEdge:
    """
    Plant a strong positive edge in 'short' holding (1-5 days) using 60 trades
    with +5% return, and 60 neutral trades for 'long' (>30 days).
    Assert 'short' is significant and positive; 'long' is not significant.
    """

    def _build_trades(self) -> list[dict]:
        trades: list[dict] = []
        # 60 short holds: 3-day window, +5% return
        for i in range(60):
            sym = f"SHORT{i:03d}"
            trades += _pair(UID, sym, buy_day=i * 2, sell_day=i * 2 + 3,
                            buy_price=100.0, sell_price=105.0)
        # 60 long holds: 40-day window, flat return
        for i in range(60):
            sym = f"LONG{i:03d}"
            trades += _pair(UID, sym, buy_day=200 + i * 2, sell_day=200 + i * 2 + 40,
                            buy_price=100.0, sell_price=100.0)
        return trades

    def test_short_edge_significant(self):
        conn = _make_db(self._build_trades())
        result = find_edges(UID, FY, conn=conn)
        assert result["status"] == "ok"

        short_segs = [
            s for s in result["all_segments"]
            if s["dimension"] == "holding_period_bucket" and s["value"] == "short"
        ]
        assert short_segs, "expected a 'short' segment"
        seg = short_segs[0]
        assert seg["trade_count"] == 60
        assert seg["significant"] is True
        assert seg["direction"] == "positive"
        assert seg["mean_return_pct"] == pytest.approx(5.0, abs=0.1)

    def test_long_neutral_not_significant(self):
        conn = _make_db(self._build_trades())
        result = find_edges(UID, FY, conn=conn)
        long_segs = [
            s for s in result["all_segments"]
            if s["dimension"] == "holding_period_bucket" and s["value"] == "long"
        ]
        assert long_segs
        seg = long_segs[0]
        # Flat return → p-value should be indeterminate (var=0) or not significant
        assert seg["significant"] is False

    def test_significant_segments_subset_of_all_segments(self):
        conn = _make_db(self._build_trades())
        result = find_edges(UID, FY, conn=conn)
        sig_set = {(s["dimension"], s["value"]) for s in result["significant_segments"]}
        all_set = {(s["dimension"], s["value"]) for s in result["all_segments"]}
        assert sig_set.issubset(all_set)


# ---------------------------------------------------------------------------
# TestDowEdge
# ---------------------------------------------------------------------------

class TestDowEdge:
    """
    Plant a Monday-buy edge: buy always on Monday (day 0 = 2024-07-01 is Monday),
    sell 2 days later with +4% return. 55 such pairs.
    Wednesday is flat (55 pairs). Assert Monday is significant, Wednesday is not.
    """

    def _weekday_of_dt(self, days: int) -> str:
        return ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                "Saturday", "Sunday"][(_BASE + timedelta(days=days)).weekday()]

    def _first_weekday(self, target_weekday: int) -> int:
        """Return the first day offset >= 0 whose weekday matches target_weekday."""
        for d in range(7):
            if (_BASE + timedelta(days=d)).weekday() == target_weekday:
                return d
        return 0  # fallback

    def _build_trades(self) -> list[dict]:
        trades: list[dict] = []
        mon_start = self._first_weekday(0)  # Monday = 0
        wed_start = self._first_weekday(2)  # Wednesday = 2

        # 50 pairs fit within FY2025 (base=Apr 1, 50×7=350 days ≤ 365)
        for i in range(50):
            sym = f"MONEYED{i:03d}"
            buy_day = mon_start + i * 7  # every Monday
            trades += _pair(UID, sym, buy_day=buy_day, sell_day=buy_day + 2,
                            buy_price=100.0, sell_price=104.0)

        for i in range(50):
            sym = f"FLATWED{i:03d}"
            buy_day = wed_start + i * 7  # every Wednesday
            trades += _pair(UID, sym, buy_day=buy_day, sell_day=buy_day + 2,
                            buy_price=100.0, sell_price=100.0)

        return trades

    def test_monday_edge_discovered(self):
        conn = _make_db(self._build_trades())
        result = find_edges(UID, FY, conn=conn)
        mon_segs = [
            s for s in result["all_segments"]
            if s["dimension"] == "entry_dow" and s["value"] == "Monday"
        ]
        assert mon_segs, "expected Monday segment"
        seg = mon_segs[0]
        assert seg["trade_count"] == 50
        assert seg["significant"] is True
        assert seg["direction"] == "positive"

    def test_wednesday_not_significant(self):
        conn = _make_db(self._build_trades())
        result = find_edges(UID, FY, conn=conn)
        wed_segs = [
            s for s in result["all_segments"]
            if s["dimension"] == "entry_dow" and s["value"] == "Wednesday"
        ]
        assert wed_segs
        assert wed_segs[0]["significant"] is False


# ---------------------------------------------------------------------------
# TestSectorEdge
# ---------------------------------------------------------------------------

class TestSectorEdge:
    """
    Plant a Technology-sector edge: 60 trades, +3% return.
    Financials: 60 trades, flat. Assert Technology significant, Financials not.
    """

    def _build_trades(self) -> list[dict]:
        tech_symbols = ["TCS", "INFY", "HCLTECH", "WIPRO", "TECHM",
                        "LTIM", "PERSISTENT", "COFORGE", "MPHASIS"]
        fin_symbols = ["HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK",
                       "BAJFINANCE", "BAJAJFINSV", "SBILIFE", "HDFCLIFE"]

        trades: list[dict] = []
        for i in range(60):
            sym = tech_symbols[i % len(tech_symbols)]
            # Use unique symbols by appending index
            sym_u = f"{sym}_{i}" if i >= len(tech_symbols) else sym
            # Spread buy days so FY window accommodates all
            trades += _pair(UID, sym_u, buy_day=i * 3, sell_day=i * 3 + 2,
                            buy_price=100.0, sell_price=103.0)

        # 55 Fin pairs: max sell_day = 200+54×3+2 = 364, within FY2025 (base Apr 1)
        for i in range(55):
            sym = fin_symbols[i % len(fin_symbols)]
            sym_u = f"{sym}_{i}" if i >= len(fin_symbols) else sym
            trades += _pair(UID, sym_u, buy_day=200 + i * 3, sell_day=200 + i * 3 + 2,
                            buy_price=100.0, sell_price=100.0)

        return trades

    def _patch_sector(self):
        """Patch _sector_for so our synthetic symbols are classified correctly."""
        from services.mirror import edge_finder as ef

        orig = ef._sector_for

        def patched(symbol: str) -> str:
            s = symbol.split("_")[0].upper()
            # Technology roster
            tech = {"TCS", "INFY", "HCLTECH", "WIPRO", "TECHM",
                    "LTIM", "PERSISTENT", "COFORGE", "MPHASIS"}
            fin = {"HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK",
                   "BAJFINANCE", "BAJAJFINSV", "SBILIFE", "HDFCLIFE"}
            if s in tech:
                return "Technology"
            if s in fin:
                return "Financials"
            return orig(symbol)

        return patch.object(ef, "_sector_for", side_effect=patched)

    def test_technology_edge_significant(self):
        with self._patch_sector():
            conn = _make_db(self._build_trades())
            result = find_edges(UID, FY, conn=conn)

        tech_segs = [
            s for s in result["all_segments"]
            if s["dimension"] == "sector" and s["value"] == "Technology"
        ]
        assert tech_segs, "expected Technology segment"
        seg = tech_segs[0]
        assert seg["trade_count"] == 60
        assert seg["significant"] is True
        assert seg["direction"] == "positive"

    def test_financials_not_significant(self):
        with self._patch_sector():
            conn = _make_db(self._build_trades())
            result = find_edges(UID, FY, conn=conn)

        fin_segs = [
            s for s in result["all_segments"]
            if s["dimension"] == "sector" and s["value"] == "Financials"
        ]
        assert fin_segs
        assert fin_segs[0]["significant"] is False


# ---------------------------------------------------------------------------
# TestFdrCorrection
# ---------------------------------------------------------------------------

class TestFdrCorrection:
    """
    Generate many segments (multiple dimensions × values) where all returns are
    drawn from N(0, 0.01) — pure noise. After BH correction the number of false
    positives should be zero or very small.
    """

    def _build_noise_trades(self) -> list[dict]:
        """50 trades per DOW (Mon-Fri) with random ±1% noise, seed=0.
        50 pairs × 7 days = 350 days ≤ 365 — all within FY2025 (base Apr 1).
        """
        import random
        rng = random.Random(0)
        trades: list[dict] = []
        dow_offsets = [0, 1, 2, 3, 4]  # Mon-Fri relative to base
        for dow_off in dow_offsets:
            for week in range(50):
                sym = f"NOISE_D{dow_off}_W{week}"
                buy_day = dow_off + week * 7
                noise = rng.gauss(0, 0.01)
                sell_price = 100 * (1 + noise)
                trades += _pair(UID, sym, buy_day=buy_day, sell_day=buy_day + 1,
                                buy_price=100.0, sell_price=sell_price)
        return trades

    def test_no_false_positives_in_pure_noise(self):
        conn = _make_db(self._build_noise_trades())
        result = find_edges(UID, FY, conn=conn)
        assert result["status"] == "ok"
        # BH at alpha=0.05 on pure noise should yield ≤ 5% false positives;
        # with only 5×3=15 segments tested we expect 0 or 1.
        sig = result["significant_segments"]
        assert len(sig) <= 1, f"too many false positives: {sig}"


# ---------------------------------------------------------------------------
# TestOutputShape
# ---------------------------------------------------------------------------

class TestOutputShape:
    def test_ok_shape_keys(self):
        trades = _neutral_pairs(n=_MIN_CLOSED_POSITIONS)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        for key in (
            "status", "fy", "closed_position_count",
            "dimensions_tested", "significant_segments",
            "all_segments", "computed_at",
        ):
            assert key in result, f"missing key: {key}"

    def test_segment_shape_keys(self):
        trades = _neutral_pairs(n=_MIN_CLOSED_POSITIONS)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        for seg in result["all_segments"]:
            for key in (
                "dimension", "value", "trade_count",
                "mean_return_pct", "win_rate", "expectancy_pct",
                "ci_lower_pct", "ci_upper_pct",
                "p_value", "q_value", "significant", "direction",
            ):
                assert key in seg, f"segment missing key: {key}"

    def test_dimensions_tested_is_list(self):
        trades = _neutral_pairs(n=_MIN_CLOSED_POSITIONS)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        assert isinstance(result["dimensions_tested"], list)

    def test_significant_is_subset_of_all(self):
        trades = _neutral_pairs(n=_MIN_CLOSED_POSITIONS)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        sig_keys = {(s["dimension"], s["value"]) for s in result["significant_segments"]}
        all_keys = {(s["dimension"], s["value"]) for s in result["all_segments"]}
        assert sig_keys.issubset(all_keys)

    def test_direction_values(self):
        trades = _neutral_pairs(n=_MIN_CLOSED_POSITIONS)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        for seg in result["all_segments"]:
            assert seg["direction"] in ("positive", "negative", "neutral")


# ---------------------------------------------------------------------------
# TestInsufficientPerSegment
# ---------------------------------------------------------------------------

class TestInsufficientPerSegment:
    """
    Segments with < MIN_SEGMENT_TRADES have no CI, no p-value, significant=False.
    """

    def test_small_segment_has_no_p_value(self):
        # Create exactly _MIN_CLOSED_POSITIONS trades all in one DOW segment —
        # far below _MIN_SEGMENT_TRADES.
        trades = _neutral_pairs(n=_MIN_CLOSED_POSITIONS)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        assert result["status"] == "ok"
        for seg in result["all_segments"]:
            if seg["trade_count"] < _MIN_SEGMENT_TRADES:
                assert seg["p_value"] is None
                assert seg["q_value"] is None
                assert seg["ci_lower_pct"] is None
                assert seg["ci_upper_pct"] is None
                assert seg["significant"] is False

    def test_large_segment_has_ci(self):
        # Build 60 short-hold, positive return pairs.
        trades: list[dict] = []
        for i in range(60):
            trades += _pair(UID, f"BIG{i:03d}",
                            buy_day=i * 2, sell_day=i * 2 + 2,
                            buy_price=100.0, sell_price=103.0)
        conn = _make_db(trades)
        result = find_edges(UID, FY, conn=conn)
        short_segs = [
            s for s in result["all_segments"]
            if s["dimension"] == "holding_period_bucket" and s["value"] == "short"
        ]
        assert short_segs
        seg = short_segs[0]
        assert seg["ci_lower_pct"] is not None
        assert seg["ci_upper_pct"] is not None
        assert seg["p_value"] is not None
