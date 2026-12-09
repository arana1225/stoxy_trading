"""Holding-period of OPEN positions, as-of today (Z20 fix).

When a user asks "if I sell MPL, is the loss STCL or LTCL?", Stoxy holds the buy
dates in user_trade_history and must COMPUTE the answer rather than asking the user
for the holding period. This covers:

  * compute_open_lot_holding(user_id, symbol) -> earliest open-lot buy date,
    days/months held as-of today, and short-vs-long-term status if sold today
    (using the same `(today - open_date).days >= 365` rule the harvest recommender
    uses). FIFO across ALL financial years (an open lot may predate the current FY).
  * a regression guard: the lot reader must match trades stored with the
    DB-canonical lowercase side ('buy'/'sell'), not uppercase.

Hermetic: a temp SQLite DB is monkeypatched in place of storage/stoxy.db; the
clock is pinned via a fixed `today` argument so the test is date-stable.
"""
from __future__ import annotations

import datetime
import sqlite3
from datetime import date

import pytest


_TRADE_DDL = """
CREATE TABLE user_trade_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    broker_account_id INTEGER,
    broker_trade_id TEXT,
    broker_order_id TEXT,
    symbol TEXT NOT NULL,
    exchange TEXT NOT NULL DEFAULT 'NSE',
    side TEXT NOT NULL CHECK(side IN ('buy', 'sell')),
    quantity REAL NOT NULL,
    price REAL NOT NULL,
    trade_ts TEXT NOT NULL,
    brokerage REAL NOT NULL DEFAULT 0,
    stt REAL NOT NULL DEFAULT 0,
    stamp_duty REAL NOT NULL DEFAULT 0,
    gst REAL NOT NULL DEFAULT 0,
    other_charges REAL NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'console_import',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE user_tax_lots (
    id TEXT PRIMARY KEY,
    user_id TEXT, symbol TEXT, fy TEXT,
    lot_open_ts TEXT, lot_close_ts TEXT,
    buy_qty REAL, remaining_qty REAL,
    cost_basis_per_share REAL, original_cost REAL,
    sell_price REAL, realized_pnl REAL, holding_days INTEGER,
    ltcg_eligible INTEGER, stcg INTEGER, corp_action_flag INTEGER,
    basis_note TEXT, created_at TEXT DEFAULT (datetime('now'))
);
"""


@pytest.fixture
def tax_db(tmp_path, monkeypatch):
    """Temp DB with trade-history + tax-lots tables, wired into lot_ledger."""
    db = tmp_path / "stoxy.db"
    con = sqlite3.connect(str(db))
    con.executescript(_TRADE_DDL)
    con.commit()
    con.close()

    import services.tax.lot_ledger as ll
    monkeypatch.setattr(ll, "_DB_PATH", db)
    return db


def _insert(db, *, user_id, symbol, side, qty, price, trade_ts, source="console_import"):
    con = sqlite3.connect(str(db))
    con.execute(
        "INSERT INTO user_trade_history "
        "(user_id, symbol, side, quantity, price, trade_ts, source) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, symbol, side, qty, price, trade_ts, source),
    )
    con.commit()
    con.close()


# --- 1. Core: short-term open position (the Z20 case) --------------------------

def test_open_position_held_under_year_is_short_term(tax_db):
    from services.tax.holding_period import compute_open_lot_holding

    # Bought 281 days before our pinned "today" — still open.
    _insert(tax_db, user_id="u1", symbol="MPL", side="buy",
            qty=100, price=50.0, trade_ts="2025-09-12T10:00:00+00:00")

    today = date(2026, 6, 20)
    res = compute_open_lot_holding("u1", "MPL", today=today)

    assert res["status"] == "ok"
    assert res["symbol"] == "MPL"
    assert res["earliest_buy_date"] == "2025-09-12"
    assert res["days_held"] == (today - date(2025, 9, 12)).days  # 281
    assert res["term_if_sold_today"] == "short"
    assert res["loss_class_if_sold_today"] == "STCL"
    assert res["gain_class_if_sold_today"] == "STCG"
    # 365 - 281 = 84 days until it would qualify as long-term.
    assert res["days_to_ltcg"] == 365 - res["days_held"]


# --- 2. Core: long-term open position -----------------------------------------

def test_open_position_held_over_year_is_long_term(tax_db):
    from services.tax.holding_period import compute_open_lot_holding

    _insert(tax_db, user_id="u1", symbol="TCS", side="buy",
            qty=10, price=3000.0, trade_ts="2024-01-10T10:00:00+00:00")

    today = date(2026, 6, 20)
    res = compute_open_lot_holding("u1", "TCS", today=today)

    assert res["status"] == "ok"
    assert res["term_if_sold_today"] == "long"
    assert res["loss_class_if_sold_today"] == "LTCL"
    assert res["gain_class_if_sold_today"] == "LTCG"
    assert res["days_to_ltcg"] == 0


# --- 3. Earliest OPEN lot drives the answer (FIFO across partial sells) --------

def test_uses_earliest_remaining_open_lot_after_partial_sell(tax_db):
    from services.tax.holding_period import compute_open_lot_holding

    # Two buys; a later sell consumes the FIRST (oldest) lot via FIFO, so the
    # earliest *remaining* open lot is the 2024 one (long-term).
    _insert(tax_db, user_id="u1", symbol="INFY", side="buy",
            qty=50, price=1400.0, trade_ts="2026-04-01T10:00:00+00:00")
    _insert(tax_db, user_id="u1", symbol="INFY", side="buy",
            qty=50, price=1500.0, trade_ts="2024-02-01T10:00:00+00:00")
    # NOTE FIFO is by trade order; oldest buy = 2024-02-01 gets matched first.
    _insert(tax_db, user_id="u1", symbol="INFY", side="sell",
            qty=50, price=1600.0, trade_ts="2026-05-01T10:00:00+00:00")

    today = date(2026, 6, 20)
    res = compute_open_lot_holding("u1", "INFY", today=today)

    assert res["status"] == "ok"
    # The 2024 lot was sold (FIFO); the remaining open lot is 2026-04-01 → short.
    assert res["earliest_buy_date"] == "2026-04-01"
    assert res["term_if_sold_today"] == "short"
    assert res["total_open_qty"] == 50


# --- 4. No open position → honest "not held" (never fabricate) -----------------

def test_no_open_position_returns_not_held(tax_db):
    from services.tax.holding_period import compute_open_lot_holding

    res = compute_open_lot_holding("u1", "WIPRO", today=date(2026, 6, 20))
    assert res["status"] == "not_held"
    assert "WIPRO" in res.get("reason", "WIPRO")


# --- 5. Fully-sold symbol is NOT an open position -----------------------------

def test_fully_closed_position_returns_not_held(tax_db):
    from services.tax.holding_period import compute_open_lot_holding

    _insert(tax_db, user_id="u1", symbol="HDFCBANK", side="buy",
            qty=10, price=1500.0, trade_ts="2024-01-01T10:00:00+00:00")
    _insert(tax_db, user_id="u1", symbol="HDFCBANK", side="sell",
            qty=10, price=1700.0, trade_ts="2026-01-01T10:00:00+00:00")

    res = compute_open_lot_holding("u1", "HDFCBANK", today=date(2026, 6, 20))
    assert res["status"] == "not_held"


# --- 6. REGRESSION: lot reader must match lowercase-stored side ---------------
# Real writers (postback, sync) store side as 'buy'/'sell' (DB CHECK enforces
# lowercase). lot_ledger historically queried 'BUY'/'SELL' → matched nothing.

def test_lot_ledger_reads_lowercase_side(tax_db):
    from services.tax.lot_ledger import build_lot_ledger

    _insert(tax_db, user_id="u1", symbol="MPL", side="buy",
            qty=100, price=50.0, trade_ts="2025-09-12T10:00:00+00:00", source="postback")

    ledger = build_lot_ledger("u1", fy=None, persist=False)
    open_lots = [l for l in ledger["lots"] if not l.get("lot_close_ts")]
    assert len(open_lots) == 1, "lowercase 'buy' must be matched by the FIFO reader"
    assert open_lots[0]["symbol"] == "MPL"
    assert open_lots[0]["remaining_qty"] == 100


# --- 7. 365-day boundary: exactly 365 days held = long-term -------------------

def test_exactly_365_days_is_long_term(tax_db):
    from services.tax.holding_period import compute_open_lot_holding

    today = date(2026, 6, 20)
    buy = today - datetime.timedelta(days=365)
    _insert(tax_db, user_id="u1", symbol="SBIN", side="buy",
            qty=5, price=600.0, trade_ts=f"{buy.isoformat()}T10:00:00+00:00")

    res = compute_open_lot_holding("u1", "SBIN", today=today)
    assert res["days_held"] == 365
    assert res["term_if_sold_today"] == "long"  # >= 365 per _LTCG_DAYS
