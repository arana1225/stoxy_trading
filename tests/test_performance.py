from __future__ import annotations
from datetime import date
from pathlib import Path
import sys
import pandas as pd
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent.parent))

from services.portfolio import performance as perf


def _trades():
    # Buy 10 RELIANCE on 2026-01-01 @ 100
    return [{"symbol": "RELIANCE", "side": "BUY", "quantity": 10, "price": 100.0,
             "trade_ts": "2026-01-01T10:00:00"}]


def _series(vals):
    return pd.Series(list(vals.values()), index=list(vals.keys()))


def test_shares_as_of_accumulates_buys_minus_sells():
    trades = [
        {"symbol": "X", "side": "BUY", "quantity": 10, "price": 1, "trade_ts": "2026-01-01T10:00:00"},
        {"symbol": "X", "side": "SELL", "quantity": 4, "price": 1, "trade_ts": "2026-01-03T10:00:00"},
    ]
    assert perf._shares_as_of(trades, "X", date(2026, 1, 2)) == 10
    assert perf._shares_as_of(trades, "X", date(2026, 1, 3)) == 6


def test_value_curve_and_alpha():
    sym = _series({date(2026, 1, 1): 100.0, date(2026, 1, 2): 110.0})
    nifty = _series({date(2026, 1, 1): 200.0, date(2026, 1, 2): 210.0})
    with patch("services.portfolio.performance._load_trades", return_value=_trades()), \
         patch("services.portfolio.price_loader.load_symbol_closes", return_value=sym), \
         patch("services.portfolio.price_loader.load_nifty_closes", return_value=nifty):
        # _today injected so the window covers the synthetic Jan dates (hermetic test)
        out = perf.compute_performance("u1", timeframe="week", _today=date(2026, 1, 2))
    # portfolio: 10*100=1000 → 10*110=1100 = +10%; nifty 200→210 = +5%; alpha = +5%
    assert out["series"][0]["portfolio"] == 100.0
    assert round(out["series"][-1]["portfolio"], 2) == 110.0
    assert round(out["portfolio_return_pct"], 2) == 10.0
    assert round(out["nifty_return_pct"], 2) == 5.0
    assert round(out["alpha_pct"], 2) == 5.0
    assert out["insufficient_history"] is False


def test_insufficient_history_when_no_trades_in_window():
    with patch("services.portfolio.performance._load_trades", return_value=[]):
        out = perf.compute_performance("u1", timeframe="week")
    assert out["insufficient_history"] is True
    assert out["series"] == []
