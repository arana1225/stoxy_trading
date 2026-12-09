"""
P1.4 — Mirror: Return Attribution Engine.

Decomposes a user's realized returns into four components:

  beta_component  — the portion of return attributable to the overall market
                    (NIFTY50 return over each position's holding period,
                    capital-weighted across all closed positions)
  selection       — gross stock-selection alpha vs. the NIFTY benchmark
                    (weighted average of: position_return - benchmark_return)
  charges_drag    — transaction costs (brokerage + STT + stamp_duty + GST +
                    other_charges); always ≤ 0
  timing          — residual money-timing effect
                    (portfolio_xirr - (beta + selection + charges_drag))
                    positive when capital was deployed/redeployed well

Method: Brinson-style attribution on a discrete trade log.
  - FIFO lot matching → closed positions  (open lots valued at latest price)
  - XIRR (Newton–Raphson) for money-weighted portfolio return
  - Capital-weighted NIFTY50 return as the beta baseline

Corp-action safety:
  Positions where the underlying price moved >25% in a single day during the
  holding period are flagged and excluded from the components (but included in
  the XIRR numerics). Full corp-action replay is P2.2.

NIFTY data: reads stocks/outputs/ohlcv_raw/NSEI_ohlcv.parquet if present,
  then falls back to ^NSEI via yfinance (cached per-process),
  then degrades to zero benchmark (flagged in data_quality_warnings).

Public interface:
  attribute(user_id, fy=None) -> dict
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections import defaultdict, deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"
_OHLCV_DIR = _REPO_ROOT / "stocks" / "outputs" / "ohlcv_raw"
_FEAT_DIR = _REPO_ROOT / "stocks" / "outputs" / "features"

# Single-day price move above this threshold triggers a corp-action flag.
_CORP_ACTION_THRESHOLD = 0.25

# Minimum closed positions required before returning attribution.
_MIN_CLOSED_POSITIONS = 3

_nifty_cache: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# DB helper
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
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# FY boundary helpers
# ---------------------------------------------------------------------------

def _fy_bounds(fy: str) -> tuple[datetime, datetime]:
    """
    Convert "FY2025" → (datetime(2024,4,1), datetime(2025,3,31,23,59,59)).
    Indian Financial Year runs April 1 – March 31.
    """
    year = int(fy[2:])
    start = datetime(year - 1, 4, 1)
    end = datetime(year, 3, 31, 23, 59, 59)
    return start, end


def _current_fy() -> str:
    now = datetime.utcnow()
    return f"FY{now.year}" if now.month >= 4 else f"FY{now.year - 1 + 1}"


# ---------------------------------------------------------------------------
# Timestamp parsing
# ---------------------------------------------------------------------------

def _parse_ts(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(str(raw).strip(), fmt)
        except ValueError:
            continue
    return datetime.utcnow()


# ---------------------------------------------------------------------------
# Trade loader
# ---------------------------------------------------------------------------

def _load_trades(
    conn: sqlite3.Connection,
    user_id: str,
    start: datetime | None,
    end: datetime | None,
) -> list[dict]:
    """Load all trade rows for user within [start, end]. All sources included."""
    query = (
        "SELECT symbol, side, quantity, price, trade_ts, "
        "brokerage, stt, stamp_duty, gst, other_charges "
        "FROM user_trade_history WHERE user_id=?"
    )
    params: list[Any] = [user_id]
    if start:
        query += " AND trade_ts >= ?"
        params.append(start.isoformat())
    if end:
        query += " AND trade_ts <= ?"
        params.append(end.isoformat())
    query += " ORDER BY trade_ts ASC"

    rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# FIFO lot matching
# ---------------------------------------------------------------------------

def _match_fifo(
    trades: list[dict],
) -> tuple[list[dict], list[dict]]:
    """
    FIFO lot matching.

    Returns:
      closed_positions — list of matched buy→sell pairs
      open_lots        — unmatched buy lots (no corresponding sell yet)

    Each closed position dict:
      symbol, qty, entry_price, entry_date, exit_price, exit_date,
      entry_charges, exit_charges
    """
    by_symbol: dict[str, list[dict]] = defaultdict(list)
    for t in sorted(trades, key=lambda x: _parse_ts(x["trade_ts"])):
        by_symbol[t["symbol"]].append(t)

    closed: list[dict] = []
    open_lots: list[dict] = []

    for symbol, sym_trades in by_symbol.items():
        lot_queue: deque[dict] = deque()

        for t in sym_trades:
            qty = float(t["quantity"])
            price = float(t["price"])
            ts = _parse_ts(t["trade_ts"])
            charges = (
                float(t.get("brokerage") or 0)
                + float(t.get("stt") or 0)
                + float(t.get("stamp_duty") or 0)
                + float(t.get("gst") or 0)
                + float(t.get("other_charges") or 0)
            )

            if t["side"].lower() == "buy":
                lot_queue.append(
                    {"qty": qty, "price": price, "date": ts, "charges": charges}
                )
            else:
                # sell — match against oldest lots (FIFO)
                qty_to_match = qty
                exit_charges_per_unit = charges / max(qty, 1e-9)

                while qty_to_match > 1e-6 and lot_queue:
                    lot = lot_queue[0]
                    matched = min(qty_to_match, lot["qty"])
                    frac = matched / lot["qty"]

                    closed.append(
                        {
                            "symbol": symbol,
                            "qty": matched,
                            "entry_price": lot["price"],
                            "entry_date": lot["date"],
                            "exit_price": price,
                            "exit_date": ts,
                            "entry_charges": lot["charges"] * frac,
                            "exit_charges": exit_charges_per_unit * matched,
                        }
                    )

                    lot["qty"] -= matched
                    lot["charges"] *= 1 - frac
                    if lot["qty"] <= 1e-6:
                        lot_queue.popleft()
                    qty_to_match -= matched

        for lot in lot_queue:
            if lot["qty"] > 1e-6:
                open_lots.append({"symbol": symbol, **lot})

    return closed, open_lots


# ---------------------------------------------------------------------------
# Price series helpers
# ---------------------------------------------------------------------------

def _load_price_series(symbol: str) -> "pd.Series | None":
    """
    Return a date-indexed close-price Series for the symbol.
    Tries feature parquet first (guaranteed presence for universe stocks),
    then ohlcv_raw parquet.
    """
    import pandas as pd

    for path in (
        _FEAT_DIR / f"{symbol}_features.parquet",
        _OHLCV_DIR / f"{symbol}_ohlcv.parquet",
    ):
        if path.exists():
            try:
                df = pd.read_parquet(path)[["date", "close"]].copy()
                df["date"] = pd.to_datetime(df["date"])
                df = df.sort_values("date").drop_duplicates("date")
                return df.set_index("date")["close"]
            except Exception:
                continue
    return None


def _price_on(series: "pd.Series", dt: datetime) -> float | None:
    """
    Nearest available price on or before dt.
    Returns None if series has no data before dt.
    """
    import pandas as pd

    target = pd.Timestamp(dt.date())
    subset = series[series.index <= target]
    if subset.empty:
        return None
    return float(subset.iloc[-1])


def _get_nifty_series(start: datetime, end: datetime) -> tuple["pd.Series | None", bool]:
    """
    Return (Series[date→close], is_available).
    Caches per-process after first successful fetch.
    """
    import pandas as pd

    if "series" in _nifty_cache:
        return _nifty_cache["series"], True

    # 1. Try local parquet
    nsei_path = _OHLCV_DIR / "NSEI_ohlcv.parquet"
    if nsei_path.exists():
        try:
            df = pd.read_parquet(nsei_path)[["date", "close"]].copy()
            df["date"] = pd.to_datetime(df["date"])
            s = df.sort_values("date").set_index("date")["close"]
            _nifty_cache["series"] = s
            return s, True
        except Exception:
            pass

    # 2. Try yfinance
    try:
        import yfinance as yf

        hist = yf.Ticker("^NSEI").history(
            start=(start - timedelta(days=30)).strftime("%Y-%m-%d"),
            end=(end + timedelta(days=5)).strftime("%Y-%m-%d"),
            interval="1d",
        )
        if not hist.empty:
            s = hist["Close"].copy()
            s.index = pd.to_datetime(s.index).tz_localize(None)
            s = s.sort_index()
            _nifty_cache["series"] = s
            return s, True
    except Exception as exc:
        logger.warning("yfinance NSEI fetch failed: %s", exc)

    return None, False


# ---------------------------------------------------------------------------
# Corp-action detection
# ---------------------------------------------------------------------------

def _has_corp_action(series: "pd.Series | None", entry: datetime, exit_: datetime) -> bool:
    """
    Return True if any single-day price change > _CORP_ACTION_THRESHOLD within
    [entry, exit_]. Catches splits and large special dividends.
    """
    if series is None:
        return False
    import pandas as pd

    mask = (series.index >= pd.Timestamp(entry.date())) & (
        series.index <= pd.Timestamp(exit_.date())
    )
    window = series[mask]
    if len(window) < 2:
        return False
    pct = window.pct_change().abs()
    return bool((pct > _CORP_ACTION_THRESHOLD).any())


# ---------------------------------------------------------------------------
# XIRR (Newton–Raphson)
# ---------------------------------------------------------------------------

def _xirr(cash_flows: list[float], dates: list[datetime]) -> float:
    """
    Solve XIRR: find r such that sum(cf / (1+r)^t_years) = 0.
    t_years measured from dates[0].  Returns 0.0 on failure.
    """
    if len(cash_flows) < 2 or not any(cf < 0 for cf in cash_flows):
        return 0.0

    t0 = dates[0]
    years = [(d - t0).total_seconds() / (365.25 * 86400) for d in dates]

    def npv(r: float) -> float:
        return sum(cf / (1 + r) ** t for cf, t in zip(cash_flows, years))

    def dnpv(r: float) -> float:
        return sum(
            -t * cf / (1 + r) ** (t + 1) for cf, t in zip(cash_flows, years)
        )

    r = 0.10
    for _ in range(200):
        f = npv(r)
        if abs(f) < 1e-9:
            return r
        df = dnpv(r)
        if abs(df) < 1e-14:
            break
        step = f / df
        r -= step
        if r <= -0.9999:
            r = -0.9
        elif r > 50:
            r = 50

    return r


# ---------------------------------------------------------------------------
# Main attribution engine
# ---------------------------------------------------------------------------

def attribute(user_id: str, fy: str | None = None) -> dict:
    """
    Compute Brinson-style return attribution for user_id.

    Parameters
    ----------
    user_id : Supabase user UUID
    fy      : "FY2025" etc., or None for lifetime

    Returns
    -------
    dict with keys:
      user_id, fy, trade_count, closed_positions, open_positions,
      portfolio_xirr, benchmark_return, benchmark_available,
      components {beta_component, selection, charges_drag, timing},
      by_symbol [...], corp_action_flags [...],
      data_quality_warnings [...], computed_at
    """
    import pandas as pd  # noqa: PLC0415

    warnings: list[str] = []
    corp_action_flags: list[str] = set()

    # --- Date bounds ---
    start: datetime | None = None
    end: datetime | None = None
    fy_label = "lifetime"
    if fy:
        start, end = _fy_bounds(fy)
        fy_label = fy

    # --- Load trades ---
    conn = _db_conn()
    try:
        trades = _load_trades(conn, user_id, start, end)
    finally:
        conn.close()

    if not trades:
        return _empty(user_id, fy_label, "no_trades")

    # --- FIFO matching ---
    closed, open_lots = _match_fifo(trades)

    if len(closed) < _MIN_CLOSED_POSITIONS:
        return _empty(
            user_id,
            fy_label,
            f"insufficient_closed_positions:{len(closed)}<{_MIN_CLOSED_POSITIONS}",
        )

    # --- Determine date range for benchmark ---
    all_dates = [_parse_ts(t["trade_ts"]) for t in trades]
    date_min = min(all_dates)
    date_max = max(all_dates)

    # --- Load NIFTY series ---
    nifty_series, benchmark_available = _get_nifty_series(date_min, date_max)

    # --- Build cash-flow lists for XIRR ---
    cf_flows: list[float] = []
    cf_dates: list[datetime] = []

    # --- Per-position attribution ---
    symbol_buckets: dict[str, dict] = {}
    clean_closed: list[dict] = []

    price_cache: dict[str, "pd.Series | None"] = {}

    for pos in closed:
        sym = pos["symbol"]

        if sym not in price_cache:
            price_cache[sym] = _load_price_series(sym)

        pseries = price_cache[sym]

        # Corp-action check
        if _has_corp_action(pseries, pos["entry_date"], pos["exit_date"]):
            corp_action_flags.add(sym)
            # Still include in XIRR cash flows
            entry_cost = pos["entry_price"] * pos["qty"] + pos["entry_charges"]
            exit_proceeds = pos["exit_price"] * pos["qty"] - pos["exit_charges"]
            cf_flows.extend([-entry_cost, exit_proceeds])
            cf_dates.extend([pos["entry_date"], pos["exit_date"]])
            continue

        # Gross holding return
        entry_val = pos["entry_price"] * pos["qty"]
        exit_val = pos["exit_price"] * pos["qty"]
        gross_return = (exit_val - entry_val) / entry_val if entry_val > 0 else 0.0

        # Net return (after charges)
        total_charges = pos["entry_charges"] + pos["exit_charges"]
        net_exit_val = exit_val - total_charges
        net_return = (net_exit_val - entry_val) / entry_val if entry_val > 0 else 0.0
        charges_return = net_return - gross_return  # ≤ 0

        # Benchmark return over holding period
        nifty_r: float = 0.0
        nifty_ok = False
        if nifty_series is not None:
            p0 = _price_on(nifty_series, pos["entry_date"])
            p1 = _price_on(nifty_series, pos["exit_date"])
            if p0 and p1 and p0 > 0:
                nifty_r = (p1 - p0) / p0
                nifty_ok = True
        if not nifty_ok:
            warnings.append(f"NIFTY price missing for {sym} [{pos['entry_date'].date()}→{pos['exit_date'].date()}]")

        pos["gross_return"] = gross_return
        pos["net_return"] = net_return
        pos["charges_return"] = charges_return
        pos["nifty_return"] = nifty_r
        pos["capital"] = entry_val
        clean_closed.append(pos)

        # Accumulate by symbol
        if sym not in symbol_buckets:
            symbol_buckets[sym] = {
                "symbol": sym,
                "positions": 0,
                "total_capital": 0.0,
                "wsum_gross": 0.0,
                "wsum_nifty": 0.0,
                "corp_action_flag": False,
            }
        b = symbol_buckets[sym]
        b["positions"] += 1
        b["total_capital"] += entry_val
        b["wsum_gross"] += gross_return * entry_val
        b["wsum_nifty"] += nifty_r * entry_val

        # Cash flows for XIRR
        cf_flows.extend([-entry_val - pos["entry_charges"], net_exit_val])
        cf_dates.extend([pos["entry_date"], pos["exit_date"]])

    # Mark corp-action symbols in by_symbol
    for sym in corp_action_flags:
        if sym in symbol_buckets:
            symbol_buckets[sym]["corp_action_flag"] = True

    # --- Include open lots valued at latest price (for XIRR only) ---
    open_count = 0
    for lot in open_lots:
        sym = lot["symbol"]
        if sym not in price_cache:
            price_cache[sym] = _load_price_series(sym)
        pseries = price_cache[sym]
        if pseries is not None and not pseries.empty:
            latest_price = float(pseries.iloc[-1])
            entry_cost = lot["price"] * lot["qty"] + lot.get("charges", 0)
            current_val = latest_price * lot["qty"]
            cf_flows.extend([-entry_cost, current_val])
            cf_dates.extend([lot["date"], pseries.index[-1].to_pydatetime()])
            open_count += 1
        else:
            warnings.append(f"No price data for open lot {sym} — excluded from XIRR")

    # --- XIRR ---
    portfolio_xirr: float = 0.0
    if len(cf_flows) >= 2 and cf_dates:
        sorted_pairs = sorted(zip(cf_dates, cf_flows), key=lambda x: x[0])
        cf_dates_s, cf_flows_s = zip(*sorted_pairs)
        portfolio_xirr = _xirr(list(cf_flows_s), list(cf_dates_s))

    # --- Aggregate components (capital-weighted across clean positions) ---
    total_capital = sum(p["capital"] for p in clean_closed)
    if total_capital <= 0 or not clean_closed:
        return _empty(user_id, fy_label, "no_clean_positions_after_corp_action_filter")

    def _wavg(field: str) -> float:
        return sum(p[field] * p["capital"] for p in clean_closed) / total_capital

    beta_component = _wavg("nifty_return")
    selection = _wavg("gross_return") - beta_component
    charges_drag = _wavg("charges_return")
    capital_weighted_return = _wavg("net_return")
    timing = portfolio_xirr - (beta_component + selection + charges_drag)

    # Benchmark annualized return (NIFTY over full period)
    benchmark_return = 0.0
    if benchmark_available and nifty_series is not None:
        p0 = _price_on(nifty_series, date_min)
        p1 = _price_on(nifty_series, date_max)
        if p0 and p1 and p0 > 0:
            total_years = (date_max - date_min).total_seconds() / (365.25 * 86400)
            if total_years > 0:
                benchmark_return = (p1 / p0) ** (1 / total_years) - 1

    # --- by_symbol summary ---
    by_symbol = []
    for sym, b in sorted(symbol_buckets.items(), key=lambda x: -x[1]["total_capital"]):
        cap = b["total_capital"]
        if cap <= 0:
            continue
        sym_return = b["wsum_gross"] / cap
        sym_nifty = b["wsum_nifty"] / cap
        by_symbol.append(
            {
                "symbol": sym,
                "positions": b["positions"],
                "total_return": round(sym_return, 6),
                "benchmark_return": round(sym_nifty, 6),
                "alpha": round(sym_return - sym_nifty, 6),
                "capital_deployed": round(cap, 2),
                "corp_action_flag": sym in corp_action_flags,
            }
        )

    if not benchmark_available:
        warnings.append("NIFTY50 benchmark unavailable — benchmark_return is 0; components use 0 benchmark")

    return {
        "user_id": user_id,
        "fy": fy_label,
        "trade_count": len(trades),
        "closed_positions": len(closed),
        "clean_positions_used": len(clean_closed),
        "open_positions": open_count,
        "portfolio_xirr": round(portfolio_xirr, 6),
        "benchmark_return": round(benchmark_return, 6),
        "benchmark_available": benchmark_available,
        "components": {
            "beta_component": round(beta_component, 6),
            "selection": round(selection, 6),
            "charges_drag": round(charges_drag, 6),
            "timing": round(timing, 6),
        },
        "by_symbol": by_symbol,
        "corp_action_flags": sorted(corp_action_flags),
        "data_quality_warnings": warnings,
        "computed_at": datetime.utcnow().isoformat(),
    }


def _empty(user_id: str, fy: str, reason: str) -> dict:
    return {
        "user_id": user_id,
        "fy": fy,
        "trade_count": 0,
        "closed_positions": 0,
        "clean_positions_used": 0,
        "open_positions": 0,
        "portfolio_xirr": 0.0,
        "benchmark_return": 0.0,
        "benchmark_available": False,
        "components": {
            "beta_component": 0.0,
            "selection": 0.0,
            "charges_drag": 0.0,
            "timing": 0.0,
        },
        "by_symbol": [],
        "corp_action_flags": [],
        "data_quality_warnings": [reason],
        "computed_at": datetime.utcnow().isoformat(),
    }


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import json
    import sys

    uid = sys.argv[1] if len(sys.argv) > 1 else "test-user-000"
    fy = sys.argv[2] if len(sys.argv) > 2 else None
    result = attribute(uid, fy)
    print(json.dumps(result, indent=2, default=str))
