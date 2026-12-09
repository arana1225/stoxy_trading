"""
Money-Weighted XIRR vs. Benchmark — P2.6

Computes the user's portfolio XIRR from trade cashflows and compares it
against a size/sector-matched benchmark (NIFTY, then sector, then size proxies).

XIRR algorithm: Newton-Raphson on the IRR equation.
Cashflow convention:
  - Buys are negative cashflows (cash out)
  - Sells and current market value are positive cashflows (cash in)

Public API:
    get_xirr_vs_benchmark(user_id, fy=None) → dict
"""

from __future__ import annotations

import logging
import sqlite3
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("stoxy.portfolio.xirr")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------

def _db_conn() -> sqlite3.Connection:
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3  # type: ignore[import]
            conn = sqlcipher3.connect(str(_DB_PATH))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(_DB_PATH))
    except ImportError:
        conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# XIRR computation
# ---------------------------------------------------------------------------

def _xirr(cashflows: List[Tuple[date, float]], guess: float = 0.1) -> Optional[float]:
    """
    Compute XIRR from [(date, amount)] pairs.
    Positive amounts = inflows; negative = outflows.
    Returns annualised rate or None if it doesn't converge.
    """
    if not cashflows or len(cashflows) < 2:
        return None

    # Sort by date
    cashflows = sorted(cashflows, key=lambda x: x[0])
    t0 = cashflows[0][0]
    years = [(cf[0] - t0).days / 365.0 for cf in cashflows]
    amounts = [cf[1] for cf in cashflows]

    def npv(rate: float) -> float:
        return sum(a / (1 + rate) ** t for a, t in zip(amounts, years))

    def dnpv(rate: float) -> float:
        return sum(-t * a / (1 + rate) ** (t + 1) for a, t in zip(amounts, years))

    rate = guess
    for _ in range(1000):
        f = npv(rate)
        df = dnpv(rate)
        if abs(df) < 1e-12:
            break
        new_rate = rate - f / df
        if abs(new_rate - rate) < 1e-8:
            return round(new_rate * 100, 4)  # percent
        rate = new_rate

    return None


# ---------------------------------------------------------------------------
# Cashflow builder
# ---------------------------------------------------------------------------

def _parse_fy(fy: Optional[str]) -> Tuple[date, date]:
    """Parse Indian FY string like '2024-25' into (start, end) dates."""
    today = date.today()
    if fy:
        try:
            start_year = int(fy.split("-")[0])
            return date(start_year, 4, 1), date(start_year + 1, 3, 31)
        except Exception:
            pass
    # Current FY
    if today.month >= 4:
        return date(today.year, 4, 1), date(today.year + 1, 3, 31)
    return date(today.year - 1, 4, 1), date(today.year, 3, 31)


def _get_trade_cashflows(user_id: str, start: date, end: date) -> List[Tuple[date, float]]:
    """
    Build cashflows from user_trade_history within [start, end].
    Buys = negative (cash out), Sells = positive (cash in).
    """
    conn = _db_conn()
    try:
        rows = conn.execute(
            """
            SELECT side, quantity, price, trade_ts
            FROM user_trade_history
            WHERE user_id=?
              AND date(trade_ts) >= ?
              AND date(trade_ts) <= ?
            ORDER BY trade_ts ASC
            """,
            (user_id, str(start), str(end)),
        ).fetchall()
    finally:
        conn.close()

    cashflows: List[Tuple[date, float]] = []
    for r in rows:
        try:
            ts = r["trade_ts"]
            # Parse date part
            trade_date = datetime.fromisoformat(ts.replace("Z", "")).date()
        except Exception:
            try:
                trade_date = date.fromisoformat(str(ts)[:10])
            except Exception:
                continue

        amount = float(r["quantity"]) * float(r["price"])
        if r["side"].lower() == "buy":
            cashflows.append((trade_date, -amount))
        else:
            cashflows.append((trade_date, +amount))

    return cashflows


def _earliest_trade_date(user_id: str) -> Optional[date]:
    """Date of the user's first-ever trade, or None if they have no trade history.
    Drives the since-inception fallback so a buy-and-hold user whose trades predate the
    current FY still gets a real lifetime XIRR (consistent with Mirror/overview, which
    read all-time trades) instead of a misleading 'import your tradebook' empty state."""
    conn = _db_conn()
    try:
        row = conn.execute(
            "SELECT MIN(date(trade_ts)) FROM user_trade_history WHERE user_id=?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row or not row[0]:
        return None
    try:
        return date.fromisoformat(str(row[0])[:10])
    except Exception:
        return None


def _get_current_holding_value(user_id: str) -> float:
    """Sum of qty × ltp for current holdings."""
    try:
        from services.portfolio.sync import get_holdings_for_user
        rows, _, _ = get_holdings_for_user(user_id)
        return sum((h.get("qty", 0) or 0) * ((h.get("ltp") or h.get("avg_price")) or 0) for h in (rows or []))
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# Benchmark XIRR
# ---------------------------------------------------------------------------

def _get_nifty_returns(start: date, end: date) -> Optional[float]:
    """Compute NIFTY50 CAGR between two dates.

    Sources NIFTY via ``price_loader`` (the single normalized loader, which handles the
    on-disk MultiIndex layout) rather than a hardcoded parquet path — the previous path
    (``stocks/outputs/ohlcv_raw/NIFTY50_ohlcv.parquet``) does not exist, so this always
    returned None even where NIFTY data was present under ``data/ohlcv/``."""
    try:
        from services.portfolio import price_loader
        nifty = price_loader.load_nifty_closes()
        if nifty is None:
            return None
        after = [ix for ix in nifty.index if ix >= start]
        if not after:
            return None
        p0 = float(nifty[after[0]])
        p1 = price_loader.close_on_or_before(nifty, end)
        days = (end - start).days
        if p1 is None or p0 <= 0 or days <= 0:
            return None
        cagr = (p1 / p0) ** (365 / days) - 1
        return round(cagr * 100, 2)
    except Exception:
        return None


def _compute_benchmark_xirr(
    cashflows: List[Tuple[date, float]],
    start: date,
    end: date,
) -> Optional[float]:
    """
    Compute money-weighted NIFTY benchmark XIRR.
    Each buy cashflow is replicated in NIFTY at the NIFTY price on that date,
    then liquidated at today's NIFTY price.
    """
    try:
        from services.portfolio import price_loader
        nifty = price_loader.load_nifty_closes()
        if nifty is None:
            return None

        def nifty_at(d: date) -> Optional[float]:
            return price_loader.close_on_or_before(nifty, d)

        nifty_today = nifty_at(date.today())
        if nifty_today is None:
            return None

        # Build notional NIFTY units purchased for each buy cashflow
        benchmark_cfs: List[Tuple[date, float]] = []
        units_held = 0.0
        for cf_date, amount in sorted(cashflows, key=lambda x: x[0]):
            if amount < 0:  # buy
                nifty_then = nifty_at(cf_date)
                if nifty_then and nifty_then > 0:
                    units = abs(amount) / nifty_then
                    units_held += units
                    benchmark_cfs.append((cf_date, amount))  # cash out
            else:  # sell
                nifty_then = nifty_at(cf_date)
                if nifty_then and units_held > 0:
                    sell_fraction = min(amount / (units_held * nifty_then), 1.0) if units_held > 0 else 0
                    units_sold = units_held * sell_fraction
                    units_held -= units_sold
                    benchmark_cfs.append((cf_date, amount))

        # Add terminal value
        if units_held > 0:
            terminal = units_held * nifty_today
            benchmark_cfs.append((date.today(), terminal))

        if len(benchmark_cfs) < 2:
            return None

        return _xirr(benchmark_cfs)
    except Exception as exc:
        logger.debug("benchmark XIRR failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Factor attribution
# ---------------------------------------------------------------------------

def _factor_attribution(user_xirr: float, benchmark_xirr: float) -> Dict[str, Any]:
    alpha = round(user_xirr - benchmark_xirr, 2)
    return {
        "alpha_pct": alpha,
        "alpha_label": (
            "outperforming" if alpha > 2 else
            "underperforming" if alpha < -2 else
            "broadly in line with"
        ),
        "benchmark": "NIFTY 50 (money-weighted)",
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_xirr_vs_benchmark(user_id: str, fy: Optional[str] = None) -> Dict[str, Any]:
    """
    Compute money-weighted XIRR from trade history and compare to NIFTY50 XIRR.

    Returns:
      {
        user_id, fy_label, start_date, end_date,
        user_xirr_pct: float | None,
        benchmark_xirr_pct: float | None,  # NIFTY50 money-weighted
        alpha_pct: float | None,
        trade_count: int,
        holding_value_inr: float,
        method_note: str,
        disclaimer: str,
      }
    """
    fy_start, fy_end = _parse_fy(fy)
    fy_label = f"{fy_start.year}-{str(fy_end.year)[-2:]}"

    explicit_fy = fy is not None
    start, end = fy_start, fy_end
    cashflows = _get_trade_cashflows(user_id, start, end)

    window_label = f"FY {fy_label}"
    since_inception = False

    # Since-inception fallback: when the DEFAULT current-FY window has no computable
    # activity (< 2 cashflows) but the user DOES have trade history, widen to their full
    # history. Keeps XIRR consistent with Mirror/overview (which read all-time trades) and
    # avoids the dishonest "import your tradebook" empty state for a buy-and-hold user who
    # already imported trades that simply predate this financial year. An EXPLICIT fy is
    # always honoured (the caller asked for that tax year).
    if not explicit_fy and len(cashflows) < 2:
        earliest = _earliest_trade_date(user_id)
        if earliest is not None:
            fb_cashflows = _get_trade_cashflows(user_id, earliest, date.today())
            if len(fb_cashflows) >= 2:
                start, end = earliest, date.today()
                cashflows = fb_cashflows
                since_inception = True
                window_label = f"Since inception ({earliest.year}–{str(end.year)[-2:]})"

    trade_count = len(cashflows)
    holding_value = _get_current_holding_value(user_id)

    user_xirr: Optional[float] = None
    benchmark_xirr: Optional[float] = None
    attribution: Dict[str, Any] = {}

    if cashflows:
        # Add terminal value (current holdings) as a positive cashflow today
        all_cfs = cashflows + [(date.today(), holding_value)]
        user_xirr = _xirr(all_cfs)

        benchmark_xirr = _compute_benchmark_xirr(cashflows, start, end)

        if user_xirr is not None and benchmark_xirr is not None:
            attribution = _factor_attribution(user_xirr, benchmark_xirr)

    return {
        "user_id": user_id,
        "fy_label": fy_label,
        "window_label": window_label,
        "since_inception": since_inception,
        "start_date": str(start),
        "end_date": str(end),
        "user_xirr_pct": user_xirr,
        "benchmark_xirr_pct": benchmark_xirr,
        "alpha_pct": attribution.get("alpha_pct"),
        "alpha_label": attribution.get("alpha_label"),
        "benchmark_name": "NIFTY 50 (money-weighted)",
        "trade_count": trade_count,
        "holding_value_inr": round(holding_value, 2),
        "method_note": (
            "XIRR computed using Newton-Raphson on actual cashflows from trade history. "
            "Terminal value uses live LTP. Benchmark is money-weighted NIFTY 50 "
            "(same buy dates and amounts, NIFTY units allocated proportionally)."
        ),
        "disclaimer": (
            "XIRR is an estimate based on imported trade history and live prices. "
            "It does not account for taxes, brokerage, or STT. "
            "Past returns are not indicative of future performance."
        ),
    }
