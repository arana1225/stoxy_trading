"""Reconstruct a portfolio value curve vs NIFTY over a timeframe.

Holdings-as-of-date come from cumulative trade history (snapshots are too recent
for long windows). Both series are rebased to 100 at window start.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger("stoxy.portfolio.performance")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"

_WINDOWS = {"week": 7, "month": 30, "quarter": 91, "year": 365}
_DISCLAIMER = ("Approximate: reconstructed from trade history and daily closes; "
               "not corporate-action adjusted. Past performance is not indicative of future results.")


def _load_trades(user_id: str) -> list[dict]:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT symbol, side, quantity, price, trade_ts FROM user_trade_history "
            "WHERE user_id = ? ORDER BY trade_ts ASC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _td(ts: str) -> date:
    return datetime.fromisoformat(str(ts).replace("Z", "")).date()


def _shares_as_of(trades: list[dict], symbol: str, d: date) -> float:
    held = 0.0
    for t in trades:
        if t["symbol"] != symbol or _td(t["trade_ts"]) > d:
            continue
        q = float(t["quantity"])
        held += q if str(t["side"]).upper().startswith("B") else -q
    return held


def compute_performance(user_id: str, *, timeframe: str = "month", _today: date | None = None) -> dict[str, Any]:
    from services.portfolio import price_loader

    days = _WINDOWS.get(timeframe, 30)
    trades = _load_trades(user_id)
    if not trades:
        return {"timeframe": timeframe, "series": [], "insufficient_history": True,
                "disclaimer": _DISCLAIMER}

    first_trade = min(_td(t["trade_ts"]) for t in trades)
    end = _today or date.today()
    start = max(end - timedelta(days=days), first_trade)

    symbols = sorted({t["symbol"] for t in trades})
    sym_series = {s: price_loader.load_symbol_closes(s) for s in symbols}
    nifty = price_loader.load_nifty_closes()
    if nifty is None:
        return {"timeframe": timeframe, "series": [], "insufficient_history": True,
                "disclaimer": _DISCLAIMER}

    # Trading days in window = NIFTY index dates within [start, end]
    win_dates = [d for d in nifty.index if start <= d <= end]
    if not win_dates:
        return {"timeframe": timeframe, "series": [], "insufficient_history": True,
                "disclaimer": _DISCLAIMER}

    def port_value(d: date) -> float:
        total = 0.0
        for s in symbols:
            sh = _shares_as_of(trades, s, d)
            if sh == 0:
                continue
            px = price_loader.close_on_or_before(sym_series.get(s), d) if sym_series.get(s) is not None else None
            if px:
                total += sh * px
        return total

    raw_port = [(d, port_value(d)) for d in win_dates]
    raw_port = [(d, v) for d, v in raw_port if v > 0]
    if not raw_port:
        return {"timeframe": timeframe, "series": [], "insufficient_history": True,
                "disclaimer": _DISCLAIMER}

    p0 = raw_port[0][1]
    n0 = price_loader.close_on_or_before(nifty, raw_port[0][0])
    series = []
    for d, v in raw_port:
        n = price_loader.close_on_or_before(nifty, d) or n0
        series.append({
            "date": d.isoformat(),
            "portfolio": round(v / p0 * 100, 4),
            "nifty": round(n / n0 * 100, 4) if n0 else 100.0,
        })

    port_ret = (raw_port[-1][1] / p0 - 1) * 100
    n_last = price_loader.close_on_or_before(nifty, raw_port[-1][0]) or n0
    nifty_ret = (n_last / n0 - 1) * 100 if n0 else 0.0

    return {
        "timeframe": timeframe,
        "start_date": raw_port[0][0].isoformat(),
        "end_date": raw_port[-1][0].isoformat(),
        "series": series,
        "portfolio_return_pct": round(port_ret, 2),
        "nifty_return_pct": round(nifty_ret, 2),
        "alpha_pct": round(port_ret - nifty_ret, 2),
        "start_value_inr": round(p0, 2),
        "end_value_inr": round(raw_port[-1][1], 2),
        "insufficient_history": False,
        "disclaimer": _DISCLAIMER,
    }
