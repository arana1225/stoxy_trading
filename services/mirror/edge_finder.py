"""
P1.6 — Mirror: Hidden Edge Finder.

Slices a user's closed positions across multiple dimensions and identifies
segments with statistically significant positive or negative expectancy.

Dimensions
----------
holding_period_bucket  — short (1–5 cal days), medium (6–30), long (31+)
entry_dow              — day of week of the buy (Monday … Friday)
sector                 — static NSE sector lookup; "OTHER" for unlisted symbols

Algorithm (per segment)
-----------------------
1. Compute per-position gross return = (exit_price / entry_price) − 1.
2. Bootstrap 95% CI (500 re-samples with replacement, seed fixed per run).
3. One-sample t-test (H0: μ = 0) — only for segments with ≥ MIN_SEGMENT_TRADES.
4. Benjamini-Hochberg FDR correction across all tested p-values.

Gates
-----
• Overall: ≥ MIN_CLOSED_POSITIONS (12) closed positions before running.
• Per-segment significance: ≥ MIN_SEGMENT_TRADES (50) trades; segments below
  this threshold appear in all_segments but are NOT significance-tested (no
  p-value, significant=False).

Return shape
------------
{
  "status": "ok" | "insufficient_data",
  "fy": str,
  "closed_position_count": int,
  "dimensions_tested": list[str],
  "significant_segments": list[Segment],
  "all_segments": list[Segment],
  "computed_at": str,
}

Segment shape:
{
  "dimension": str,
  "value": str,
  "trade_count": int,
  "mean_return_pct": float,
  "win_rate": float,
  "expectancy_pct": float,       # = mean_return_pct (alias for UI clarity)
  "ci_lower_pct": float | None,  # 95% bootstrap lower bound
  "ci_upper_pct": float | None,  # 95% bootstrap upper bound
  "p_value": float | None,
  "q_value": float | None,       # BH-adjusted
  "significant": bool,
  "direction": "positive" | "negative" | "neutral",
}

Public interface
----------------
  find_edges(user_id, fy=None, *, conn=None) -> dict
"""

from __future__ import annotations

import logging
import os
import random
import sqlite3
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"

# Gate: minimum closed positions for the whole run.
_MIN_CLOSED_POSITIONS = 12

# Gate: minimum trades in a segment before running significance test.
_MIN_SEGMENT_TRADES = 50

# Bootstrap parameters.
_BOOTSTRAP_N = 500
_BOOTSTRAP_SEED = 42

# BH FDR significance level.
_FDR_ALPHA = 0.05

# ---------------------------------------------------------------------------
# Static NSE sector lookup (V1 — covers the ~47-stock Stoxy universe)
# ---------------------------------------------------------------------------

_SECTOR: dict[str, str] = {
    # Financials
    "HDFCBANK": "Financials",
    "ICICIBANK": "Financials",
    "SBIN": "Financials",
    "AXISBANK": "Financials",
    "KOTAKBANK": "Financials",
    "BAJFINANCE": "Financials",
    "BAJAJFINSV": "Financials",
    "SBILIFE": "Financials",
    "HDFCLIFE": "Financials",
    "ICICIGI": "Financials",
    "SHRIRAMFIN": "Financials",
    # Technology
    "TCS": "Technology",
    "INFY": "Technology",
    "HCLTECH": "Technology",
    "WIPRO": "Technology",
    "TECHM": "Technology",
    "LTIM": "Technology",
    "PERSISTENT": "Technology",
    "COFORGE": "Technology",
    # Energy & Utilities
    "RELIANCE": "Energy",
    "ONGC": "Energy",
    "BPCL": "Energy",
    "NTPC": "Energy",
    "POWERGRID": "Energy",
    "ADANIGREEN": "Energy",
    "TATAPOWER": "Energy",
    "ADANIPORTS": "Infrastructure",
    # Industrials & Infrastructure
    "LT": "Industrials",
    "SIEMENS": "Industrials",
    "BEL": "Industrials",
    "HAL": "Industrials",
    # Consumer
    "HINDUNILVR": "Consumer Staples",
    "BRITANNIA": "Consumer Staples",
    "ITC": "Consumer Staples",
    "NESTLEIND": "Consumer Staples",
    "TATACONSUM": "Consumer Staples",
    "DABUR": "Consumer Staples",
    "MARICO": "Consumer Staples",
    "ASIANPAINT": "Consumer Discretionary",
    "MARUTI": "Consumer Discretionary",
    "BAJAJ-AUTO": "Consumer Discretionary",
    "EICHERMOT": "Consumer Discretionary",
    "TATAMOTORS": "Consumer Discretionary",
    # Pharma & Healthcare
    "SUNPHARMA": "Pharma",
    "DRREDDY": "Pharma",
    "CIPLA": "Pharma",
    "DIVISLAB": "Pharma",
    "APOLLOHOSP": "Healthcare",
    # Telecom
    "BHARTIARTL": "Telecom",
    # Metals & Mining
    "JSWSTEEL": "Metals",
    "TATASTEEL": "Metals",
    "HINDALCO": "Metals",
    "COALINDIA": "Metals",
    # IT Services (mid/small)
    "MPHASIS": "Technology",
    # Cement
    "ULTRACEMCO": "Materials",
    "GRASIM": "Materials",
    "SHREECEM": "Materials",
    # Others
    "ADANIENT": "Conglomerate",
    "TITAN": "Consumer Discretionary",
    "DMART": "Consumer Discretionary",
}


def _sector_for(symbol: str) -> str:
    return _SECTOR.get(symbol.upper(), "OTHER")


# ---------------------------------------------------------------------------
# DB / shared helpers (mirrored from attribution.py — kept separate to avoid
# coupling private functions across sibling modules)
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


def _fy_bounds(fy: str) -> tuple[datetime, datetime]:
    year = int(fy[2:])
    return datetime(year - 1, 4, 1), datetime(year, 3, 31, 23, 59, 59)


def _current_fy() -> str:
    now = datetime.utcnow()
    return f"FY{now.year}" if now.month >= 4 else f"FY{now.year}"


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


def _load_trades(
    conn: sqlite3.Connection,
    user_id: str,
    start: datetime | None,
    end: datetime | None,
) -> list[dict]:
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


def _match_fifo(trades: list[dict]) -> list[dict]:
    """FIFO lot matching. Returns closed positions only."""
    by_symbol: dict[str, list[dict]] = defaultdict(list)
    for t in sorted(trades, key=lambda x: _parse_ts(x["trade_ts"])):
        by_symbol[t["symbol"]].append(t)

    closed: list[dict] = []

    for symbol, sym_trades in by_symbol.items():
        lot_queue: deque[dict] = deque()
        for t in sym_trades:
            qty = float(t["quantity"])
            price = float(t["price"])
            ts = _parse_ts(t["trade_ts"])

            if t["side"].lower() == "buy":
                lot_queue.append({"qty": qty, "price": price, "date": ts})
            else:
                qty_rem = qty
                while qty_rem > 1e-6 and lot_queue:
                    lot = lot_queue[0]
                    matched = min(qty_rem, lot["qty"])
                    closed.append(
                        {
                            "symbol": symbol,
                            "qty": matched,
                            "entry_price": lot["price"],
                            "entry_date": lot["date"],
                            "exit_price": price,
                            "exit_date": ts,
                        }
                    )
                    lot["qty"] -= matched
                    if lot["qty"] <= 1e-6:
                        lot_queue.popleft()
                    qty_rem -= matched

    return closed


# ---------------------------------------------------------------------------
# Segmentation
# ---------------------------------------------------------------------------

_DOW_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _holding_bucket(entry_date: datetime, exit_date: datetime) -> str:
    cal_days = max((exit_date - entry_date).days, 0)
    if cal_days <= 5:
        return "short"
    if cal_days <= 30:
        return "medium"
    return "long"


def _segment_positions(closed: list[dict]) -> dict[tuple[str, str], list[float]]:
    """
    Returns a dict keyed by (dimension, value) → list of gross returns (decimal).
    """
    segments: dict[tuple[str, str], list[float]] = defaultdict(list)

    for pos in closed:
        ret = (pos["exit_price"] / pos["entry_price"]) - 1.0

        dim_values = [
            ("holding_period_bucket", _holding_bucket(pos["entry_date"], pos["exit_date"])),
            ("entry_dow", _DOW_NAMES[pos["entry_date"].weekday()]),
            ("sector", _sector_for(pos["symbol"])),
        ]

        for dim, val in dim_values:
            segments[(dim, val)].append(ret)

    return dict(segments)


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _bootstrap_ci(
    returns: list[float],
    n: int = _BOOTSTRAP_N,
    seed: int = _BOOTSTRAP_SEED,
) -> tuple[float, float]:
    """Return (lower_2.5%, upper_97.5%) bootstrap confidence interval for mean."""
    rng = random.Random(seed)
    k = len(returns)
    means: list[float] = []
    for _ in range(n):
        sample = [returns[rng.randrange(k)] for _ in range(k)]
        means.append(_mean(sample))
    means.sort()
    lo = means[int(0.025 * n)]
    hi = means[int(0.975 * n)]
    return lo, hi


def _ttest_1samp_p(returns: list[float]) -> float | None:
    """One-sample t-test (H0: μ = 0). Returns p-value or None on failure."""
    n = len(returns)
    if n < 2:
        return None
    mu = _mean(returns)
    var = sum((x - mu) ** 2 for x in returns) / (n - 1)
    if var == 0:
        # All returns identical; if mean ≠ 0 the t-stat is ∞ → p → 0.
        return 0.0 if abs(mu) > 1e-12 else None
    import math
    se = math.sqrt(var / n)
    t_stat = mu / se
    # Approximate two-sided p via the Student-t CDF (scipy if available, else
    # normal approximation which is fine for n ≥ 30).
    try:
        from scipy.stats import t as t_dist  # type: ignore[import]
        p = float(2 * t_dist.sf(abs(t_stat), df=n - 1))
    except ImportError:
        import math
        # Normal approximation
        p = float(2 * (1 - _norm_cdf(abs(t_stat))))
    return max(min(p, 1.0), 0.0)


def _norm_cdf(z: float) -> float:
    """Standard normal CDF via math.erfc."""
    import math
    return 0.5 * math.erfc(-z / math.sqrt(2))


def _bh_fdr(
    indices: list[int],
    p_values: list[float],
    alpha: float = _FDR_ALPHA,
) -> dict[int, float]:
    """
    Benjamini-Hochberg correction.

    Parameters
    ----------
    indices   : original positions in the caller's list (for mapping back)
    p_values  : raw p-values (must be same length as indices)

    Returns
    -------
    dict mapping original index → BH-adjusted q-value
    """
    if not p_values:
        return {}

    n = len(p_values)
    # Sort by ascending p-value
    order = sorted(range(n), key=lambda i: p_values[i])
    sorted_p = [p_values[i] for i in order]

    # BH formula: q_i = p_i * n / rank  (rank = 1-based)
    q = [min(sorted_p[i] * n / (i + 1), 1.0) for i in range(n)]

    # Enforce monotonicity: q[i] = min(q[i], q[i+1], …, q[n-1])
    for i in range(n - 2, -1, -1):
        q[i] = min(q[i], q[i + 1])

    # Map back to original indices
    result: dict[int, float] = {}
    for rank, orig_pos in enumerate(order):
        result[indices[orig_pos]] = q[rank]
    return result


# ---------------------------------------------------------------------------
# Segment builder
# ---------------------------------------------------------------------------

def _build_segment(
    dimension: str,
    value: str,
    returns: list[float],
) -> dict:
    n = len(returns)
    mean_ret = _mean(returns)
    mean_pct = round(mean_ret * 100, 4)
    win_rate = round(sum(1 for r in returns if r > 0) / n, 4) if n > 0 else 0.0
    direction = "positive" if mean_ret > 0 else ("negative" if mean_ret < 0 else "neutral")

    return {
        "dimension": dimension,
        "value": value,
        "trade_count": n,
        "mean_return_pct": mean_pct,
        "win_rate": win_rate,
        "expectancy_pct": mean_pct,
        "ci_lower_pct": None,
        "ci_upper_pct": None,
        "p_value": None,
        "q_value": None,
        "significant": False,
        "direction": direction,
    }


# ---------------------------------------------------------------------------
# Main public function
# ---------------------------------------------------------------------------

def find_edges(
    user_id: str,
    fy: str | None = None,
    *,
    conn: sqlite3.Connection | None = None,
) -> dict:
    """
    Find trade segments with statistically significant positive or negative
    expectancy for the given user in the given financial year.

    Parameters
    ----------
    user_id : Supabase user ID
    fy      : "FY2025", "FY2026", etc.  Defaults to current FY.
    conn    : existing SQLite connection (injected in tests; otherwise opened here)

    Returns
    -------
    dict — see module docstring for full schema.
    """
    fy = fy or _current_fy()
    start, end = _fy_bounds(fy)

    close_conn = conn is None
    if conn is None:
        conn = _db_conn()

    try:
        return _find_edges_inner(conn, user_id, fy, start, end)
    finally:
        if close_conn:
            conn.close()


def _find_edges_inner(
    conn: sqlite3.Connection,
    user_id: str,
    fy: str,
    start: datetime,
    end: datetime,
) -> dict:
    computed_at = datetime.utcnow().isoformat()

    trades = _load_trades(conn, user_id, start, end)
    closed = _match_fifo(trades)

    if len(closed) < _MIN_CLOSED_POSITIONS:
        return {
            "status": "insufficient_data",
            "reason": f"need ≥{_MIN_CLOSED_POSITIONS} closed positions; found {len(closed)}",
            "fy": fy,
            "closed_position_count": len(closed),
            "computed_at": computed_at,
        }

    segments_map = _segment_positions(closed)

    # Build raw segment dicts and collect those eligible for significance testing.
    all_segments: list[dict] = []
    testable_indices: list[int] = []
    testable_p: list[float] = []

    for (dim, val), returns in sorted(segments_map.items()):
        seg = _build_segment(dim, val, returns)

        if len(returns) >= _MIN_SEGMENT_TRADES:
            # Bootstrap CI
            lo, hi = _bootstrap_ci(returns)
            seg["ci_lower_pct"] = round(lo * 100, 4)
            seg["ci_upper_pct"] = round(hi * 100, 4)

            # t-test
            p = _ttest_1samp_p(returns)
            if p is not None:
                seg["p_value"] = round(p, 6)
                testable_indices.append(len(all_segments))
                testable_p.append(p)

        all_segments.append(seg)

    # BH FDR correction on all tested p-values.
    q_map = _bh_fdr(testable_indices, testable_p, alpha=_FDR_ALPHA)
    for idx, q_val in q_map.items():
        all_segments[idx]["q_value"] = round(q_val, 6)
        if q_val < _FDR_ALPHA:
            all_segments[idx]["significant"] = True

    significant = [s for s in all_segments if s["significant"]]

    dimensions_tested = sorted({s["dimension"] for s in all_segments})

    return {
        "status": "ok",
        "fy": fy,
        "closed_position_count": len(closed),
        "dimensions_tested": dimensions_tested,
        "significant_segments": significant,
        "all_segments": all_segments,
        "computed_at": computed_at,
    }
