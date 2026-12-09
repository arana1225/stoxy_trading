"""Tests for services/portfolio/xirr.py — money-weighted XIRR window selection.

Focus: the since-inception fallback (reconcile with Mirror/overview which use all-time
trades) and the benchmark sourcing NIFTY via price_loader (single normalized source).
"""
from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from services.portfolio import xirr as xirr_mod

pytestmark = [pytest.mark.integration, pytest.mark.money]

_TODAY = datetime.date.today()


def _seed_db(tmp_path: Path, trades: list[tuple]) -> Path:
    """Minimal user_trade_history table. trades = [(user, symbol, side, qty, price, ts)]."""
    db = tmp_path / "xirr.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE user_trade_history "
        "(user_id TEXT, symbol TEXT, side TEXT, quantity REAL, price REAL, trade_ts TEXT)"
    )
    conn.executemany(
        "INSERT INTO user_trade_history VALUES (?,?,?,?,?,?)", trades
    )
    conn.commit()
    conn.close()
    return db


@pytest.fixture
def patched(monkeypatch):
    """Fixed holdings value; NIFTY disabled by default so window logic is isolated."""
    monkeypatch.setattr(xirr_mod, "_get_current_holding_value", lambda uid: 120000.0)
    from services.portfolio import price_loader
    monkeypatch.setattr(price_loader, "load_nifty_closes", lambda: None)
    return monkeypatch


def _days_ago(n: int) -> str:
    return str(_TODAY - datetime.timedelta(days=n))


class TestSinceInceptionFallback:
    def test_defaults_to_since_inception_when_current_fy_empty(self, tmp_path, patched):
        # Both trades are >1yr old → prior FY → the default current-FY window is empty.
        trades = [
            ("u1", "RELIANCE", "buy", 10, 2000.0, _days_ago(500)),
            ("u1", "RELIANCE", "buy", 5, 2200.0, _days_ago(450)),
        ]
        patched.setattr(xirr_mod, "_DB_PATH", _seed_db(tmp_path, trades))
        out = xirr_mod.get_xirr_vs_benchmark("u1")
        assert out["since_inception"] is True
        assert out["trade_count"] == 2
        assert out["user_xirr_pct"] is not None  # a real lifetime number, not None
        assert out["window_label"].lower().startswith("since inception")

    def test_explicit_fy_never_falls_back(self, tmp_path, patched):
        # A single old trade; caller explicitly asks for a (populated-or-not) FY → honour it.
        trades = [("u1", "RELIANCE", "buy", 10, 2000.0, _days_ago(500))]
        patched.setattr(xirr_mod, "_DB_PATH", _seed_db(tmp_path, trades))
        fy = f"{_TODAY.year}-{str(_TODAY.year + 1)[-2:]}"  # current FY, no trades in it
        out = xirr_mod.get_xirr_vs_benchmark("u1", fy=fy)
        assert out["since_inception"] is False
        assert out["user_xirr_pct"] is None
        assert out["window_label"].startswith("FY")

    def test_current_fy_with_trades_uses_fy_window(self, tmp_path, patched):
        trades = [
            ("u1", "RELIANCE", "buy", 10, 2000.0, _days_ago(6)),
            ("u1", "RELIANCE", "sell", 5, 2300.0, _days_ago(2)),
        ]
        patched.setattr(xirr_mod, "_DB_PATH", _seed_db(tmp_path, trades))
        out = xirr_mod.get_xirr_vs_benchmark("u1")
        assert out["since_inception"] is False
        assert out["window_label"].startswith("FY")
        assert out["trade_count"] == 2

    def test_no_trades_at_all_stays_empty(self, tmp_path, patched):
        patched.setattr(xirr_mod, "_DB_PATH", _seed_db(tmp_path, []))
        out = xirr_mod.get_xirr_vs_benchmark("u1")
        assert out["user_xirr_pct"] is None
        assert out["trade_count"] == 0
        assert out["since_inception"] is False


class TestBenchmarkPath:
    def test_benchmark_sources_nifty_via_price_loader(self, tmp_path, monkeypatch):
        # Synthetic rising NIFTY covering the trade window → benchmark must compute
        # (proves it no longer reads the missing stocks/outputs/ohlcv_raw path).
        import pandas as pd
        idx = [_TODAY - datetime.timedelta(days=d) for d in range(600, -1, -1)]
        series = pd.Series([15000.0 + i * 4 for i in range(len(idx))], index=idx)
        from services.portfolio import price_loader
        monkeypatch.setattr(price_loader, "load_nifty_closes", lambda: series)
        monkeypatch.setattr(xirr_mod, "_get_current_holding_value", lambda uid: 50000.0)
        trades = [
            ("u1", "X", "buy", 10, 2000.0, _days_ago(500)),
            ("u1", "X", "buy", 5, 2100.0, _days_ago(400)),
        ]
        monkeypatch.setattr(xirr_mod, "_DB_PATH", _seed_db(tmp_path, trades))
        out = xirr_mod.get_xirr_vs_benchmark("u1")
        assert out["benchmark_xirr_pct"] is not None
