"""PR-3 — `_has_trade_history` flag on the portfolio overview.

Trade-derived capability (XIRR, performance, attribution, behavioral, bleed, tax) reads
`user_trade_history`, not the holdings snapshot. The overview exposes `has_trade_history`
so import-gated layers render an "Import trades to unlock …" CTA instead of a blank/₹0.
"""
from __future__ import annotations

import sqlite3

from services.portfolio import overview as ov


def _make_db(path):
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE user_trade_history "
        "(user_id TEXT, symbol TEXT, side TEXT, quantity REAL, price REAL, trade_ts TEXT)"
    )
    conn.commit()
    return conn


def test_has_trade_history_false_when_no_trades(tmp_path, monkeypatch):
    db = tmp_path / "stoxy.db"
    _make_db(db).close()
    monkeypatch.setattr(ov, "_DB_PATH", db)
    assert ov._has_trade_history("user-1") is False


def test_has_trade_history_true_with_trades(tmp_path, monkeypatch):
    db = tmp_path / "stoxy.db"
    conn = _make_db(db)
    conn.execute(
        "INSERT INTO user_trade_history VALUES (?,?,?,?,?,?)",
        ("user-1", "RELIANCE", "buy", 10, 2500.0, "2026-01-02T10:00:00"),
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(ov, "_DB_PATH", db)
    assert ov._has_trade_history("user-1") is True
    # scoped per user — a different user with no rows is False
    assert ov._has_trade_history("user-2") is False


def test_has_trade_history_safe_when_table_missing(tmp_path, monkeypatch):
    db = tmp_path / "empty.db"
    sqlite3.connect(str(db)).close()  # no table
    monkeypatch.setattr(ov, "_DB_PATH", db)
    assert ov._has_trade_history("user-1") is False
