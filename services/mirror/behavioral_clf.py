"""
P1.5 — Mirror: Behavioral Pattern Classifier (V1 rules).

Classifies a user's trade log into behavioral archetypes and patterns.
All patterns are computed from the user's own trade history — no market prediction.

Seven patterns (V1 statistical thresholds):
  1. disposition_effect   — holds losers longer than winners (avg hold-time ratio)
  2. overtrading          — transaction cost drag as % of gross realized P&L
  3. fomo_entry           — buys after the stock ran up >5% in the prior 3 days
  4. revenge_trading      — buys within 60 min of a realized loss (any symbol)
  5. panic_exit           — sells within 2 calendar days of a NIFTY >4% down-day
  6. no_stop_discipline   — positions that experienced >15% intra-holding drawdown
  7. oversizing           — single symbol > 25% of total deployed capital

Public interface:
  classify(user_id, fy=None) -> dict
  Gate: requires ≥12 trades (behavioral.min_trades_v1).

Output shape (ok):
  {status, user_id, fy, trade_count, archetype,
   patterns: [{name, score, confidence, evidence_count}], computed_at}

Output shape (insufficient):
  {status: "insufficient_data", min_trades_required, trade_count, user_id, fy}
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

_MIN_TRADES = 12
_MODEL_VERSION = "v1"

# Pattern detection thresholds
_FOMO_LOOKBACK_DAYS = 3
_FOMO_THRESHOLD = 0.05        # stock ran up >5% in prior 3 days = FOMO context
_REVENGE_WINDOW_MINUTES = 60  # buy within 60 min of a realized loss
_PANIC_NIFTY_DROP = 0.04      # NIFTY drop > 4% qualifies as panic context
_PANIC_WINDOW_DAYS = 2        # sells within 2 days of the drop
_NO_STOP_DRAWDOWN = 0.15      # >15% intra-holding drawdown = no-stop signal
_OVERSIZE_THRESHOLD = 0.25    # single-symbol capital > 25% of total = oversizing
_HIGH_PATTERN_SCORE = 0.40    # threshold for a pattern to "dominate" the archetype

ARCHETYPE_MAP: dict[str, str] = {
    "disposition_effect": "Disposition Trader",
    "overtrading": "Overtrade-and-Bleed",
    "fomo_entry": "FOMO Chaser",
    "revenge_trading": "Revenge Trader",
    "panic_exit": "Panic Seller",
    "no_stop_discipline": "No-Stop Undisciplined",
    "oversizing": "Oversizer",
}

# Per-process NIFTY series cache (separate from attribution.py's cache)
_nifty_cache: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------

def _db_conn_local() -> sqlite3.Connection:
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
# FY helpers (matches attribution.py convention)
# ---------------------------------------------------------------------------

def _fy_bounds(fy: str) -> tuple[datetime, datetime]:
    """FY2025 → (2024-04-01, 2025-03-31 23:59:59)."""
    year = int(fy[2:])
    return datetime(year - 1, 4, 1), datetime(year, 3, 31, 23, 59, 59)


def _current_fy() -> str:
    now = datetime.utcnow()
    # Matches attribution.py convention for backward compat.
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

def _match_fifo(trades: list[dict]) -> tuple[list[dict], list[dict]]:
    """
    FIFO lot matching; returns (closed_positions, open_lots).
    Each closed position: {symbol, qty, entry_price, entry_date, exit_price,
                           exit_date, entry_charges, exit_charges}.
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
    """Date-indexed close-price Series from feature or ohlcv_raw parquet."""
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
    import pandas as pd

    target = pd.Timestamp(dt.date())
    subset = series[series.index <= target]
    return float(subset.iloc[-1]) if not subset.empty else None


def _get_nifty_series(start: datetime, end: datetime) -> "pd.Series | None":
    import pandas as pd

    if "series" in _nifty_cache:
        return _nifty_cache["series"]

    nsei_path = _OHLCV_DIR / "NSEI_ohlcv.parquet"
    if nsei_path.exists():
        try:
            df = pd.read_parquet(nsei_path)[["date", "close"]].copy()
            df["date"] = pd.to_datetime(df["date"])
            s = df.sort_values("date").set_index("date")["close"]
            _nifty_cache["series"] = s
            return s
        except Exception:
            pass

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
            return s
    except Exception as exc:
        logger.warning("yfinance NSEI fetch failed: %s", exc)

    return None


# ---------------------------------------------------------------------------
# Confidence helper
# ---------------------------------------------------------------------------

def _confidence(evidence_count: int) -> str:
    if evidence_count >= 20:
        return "high"
    if evidence_count >= 8:
        return "medium"
    if evidence_count >= 3:
        return "low"
    return "insufficient"


# ---------------------------------------------------------------------------
# Pattern 1 — Disposition Effect
# ---------------------------------------------------------------------------

def _score_disposition(closed: list[dict]) -> dict:
    """
    Avg hold days for losing positions vs winning positions.
    Score = clamp((avg_loser_days / avg_winner_days - 1) / 2, 0, 1).
    High score when losers are held much longer than winners.
    """
    winners = [p for p in closed if p["exit_price"] > p["entry_price"]]
    losers = [p for p in closed if p["exit_price"] < p["entry_price"]]

    if not winners or not losers:
        return {
            "name": "disposition_effect",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": len(closed),
        }

    def _avg_days(positions: list[dict]) -> float:
        return sum(
            (p["exit_date"] - p["entry_date"]).total_seconds() / 86400
            for p in positions
        ) / len(positions)

    avg_w = _avg_days(winners)
    avg_l = _avg_days(losers)

    if avg_w < 0.5:
        score = 0.0
    else:
        ratio = avg_l / avg_w
        score = min(max((ratio - 1.0) / 2.0, 0.0), 1.0)

    return {
        "name": "disposition_effect",
        "score": round(score, 4),
        "confidence": _confidence(len(winners) + len(losers)),
        "evidence_count": len(winners) + len(losers),
    }


# ---------------------------------------------------------------------------
# Pattern 2 — Overtrading
# ---------------------------------------------------------------------------

def _score_overtrading(trades: list[dict], closed: list[dict]) -> dict:
    """
    Total transaction charges as a fraction of |gross realized P&L|.
    Score = min(total_charges / max(|gross_pnl|, 1.0), 1.0).
    """
    total_charges = sum(
        float(t.get("brokerage") or 0)
        + float(t.get("stt") or 0)
        + float(t.get("stamp_duty") or 0)
        + float(t.get("gst") or 0)
        + float(t.get("other_charges") or 0)
        for t in trades
    )
    gross_pnl = sum(
        (p["exit_price"] - p["entry_price"]) * p["qty"] for p in closed
    )
    evidence_count = len(trades)
    if evidence_count == 0:
        return {
            "name": "overtrading",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": 0,
        }

    score = min(total_charges / max(abs(gross_pnl), 1.0), 1.0)
    return {
        "name": "overtrading",
        "score": round(score, 4),
        "confidence": _confidence(evidence_count),
        "evidence_count": evidence_count,
    }


# ---------------------------------------------------------------------------
# Pattern 3 — FOMO Entry
# ---------------------------------------------------------------------------

def _score_fomo_entry(trades: list[dict], price_cache: dict) -> dict:
    """
    Fraction of buy trades where the stock had run up >_FOMO_THRESHOLD in the
    prior _FOMO_LOOKBACK_DAYS trading days.
    """
    buys = [t for t in trades if t["side"].lower() == "buy"]
    if not buys:
        return {
            "name": "fomo_entry",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": 0,
        }

    fomo_count = 0
    checked = 0
    for t in buys:
        symbol = t["symbol"]
        series = price_cache.get(symbol)
        if series is None:
            continue
        ts = _parse_ts(t["trade_ts"])
        p_before = _price_on(series, ts - timedelta(days=_FOMO_LOOKBACK_DAYS))
        p_prev = _price_on(series, ts - timedelta(days=1))
        if p_before is None or p_prev is None or p_before <= 0:
            continue
        checked += 1
        if (p_prev - p_before) / p_before > _FOMO_THRESHOLD:
            fomo_count += 1

    if checked == 0:
        return {
            "name": "fomo_entry",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": 0,
        }

    return {
        "name": "fomo_entry",
        "score": round(fomo_count / checked, 4),
        "confidence": _confidence(checked),
        "evidence_count": checked,
    }


# ---------------------------------------------------------------------------
# Pattern 4 — Revenge Trading
# ---------------------------------------------------------------------------

def _score_revenge_trading(trades: list[dict], closed: list[dict]) -> dict:
    """
    Fraction of realized losses followed by any buy within _REVENGE_WINDOW_MINUTES.
    """
    loss_exits: list[datetime] = sorted(
        p["exit_date"] for p in closed if p["exit_price"] < p["entry_price"]
    )
    if not loss_exits:
        return {
            "name": "revenge_trading",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": 0,
        }

    buy_timestamps: list[datetime] = sorted(
        _parse_ts(t["trade_ts"]) for t in trades if t["side"].lower() == "buy"
    )
    window = timedelta(minutes=_REVENGE_WINDOW_MINUTES)

    revenge_count = 0
    for loss_ts in loss_exits:
        for buy_ts in buy_timestamps:
            if buy_ts > loss_ts and (buy_ts - loss_ts) <= window:
                revenge_count += 1
                break  # at most one revenge buy per loss event

    evidence_count = len(loss_exits)
    return {
        "name": "revenge_trading",
        "score": round(revenge_count / evidence_count, 4),
        "confidence": _confidence(evidence_count),
        "evidence_count": evidence_count,
    }


# ---------------------------------------------------------------------------
# Pattern 5 — Panic Exit
# ---------------------------------------------------------------------------

def _score_panic_exit(trades: list[dict], nifty: "pd.Series | None") -> dict:
    """
    Fraction of sell trades occurring within _PANIC_WINDOW_DAYS of a NIFTY
    down-day exceeding _PANIC_NIFTY_DROP.
    """
    sells = [t for t in trades if t["side"].lower() == "sell"]

    if nifty is None:
        return {
            "name": "panic_exit",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": 0,
        }
    if not sells:
        return {
            "name": "panic_exit",
            "score": 0.0,
            "confidence": _confidence(0),
            "evidence_count": 0,
        }

    nifty_returns = nifty.pct_change()
    down_day_dates: set[str] = {
        str(d.date())
        for d in nifty_returns[nifty_returns < -_PANIC_NIFTY_DROP].index
    }

    panic_count = 0
    checked = len(sells)
    for t in sells:
        ts = _parse_ts(t["trade_ts"])
        # Check if any of the prior _PANIC_WINDOW_DAYS+1 days was a NIFTY down-day
        for look_back in range(1, _PANIC_WINDOW_DAYS + 2):
            d_str = str((ts - timedelta(days=look_back)).date())
            if d_str in down_day_dates:
                panic_count += 1
                break

    return {
        "name": "panic_exit",
        "score": round(panic_count / checked, 4),
        "confidence": _confidence(checked),
        "evidence_count": checked,
    }


# ---------------------------------------------------------------------------
# Pattern 6 — No-Stop Discipline
# ---------------------------------------------------------------------------

def _score_no_stop(closed: list[dict], price_cache: dict) -> dict:
    """
    Fraction of closed positions where the daily close price dropped more than
    _NO_STOP_DRAWDOWN below the entry price during the holding window.
    Uses parquet price series as a proxy (full GTT check is P2+).
    """
    if not closed:
        return {
            "name": "no_stop_discipline",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": 0,
        }

    import pandas as pd

    no_stop_count = 0
    checked = 0

    for p in closed:
        symbol = p["symbol"]
        series = price_cache.get(symbol)
        if series is None:
            continue
        mask = (series.index >= pd.Timestamp(p["entry_date"].date())) & (
            series.index <= pd.Timestamp(p["exit_date"].date())
        )
        window = series[mask]
        if window.empty:
            continue
        checked += 1
        min_price = float(window.min())
        drawdown = (min_price - p["entry_price"]) / p["entry_price"]
        if drawdown < -_NO_STOP_DRAWDOWN:
            no_stop_count += 1

    if checked == 0:
        return {
            "name": "no_stop_discipline",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": 0,
        }

    return {
        "name": "no_stop_discipline",
        "score": round(no_stop_count / checked, 4),
        "confidence": _confidence(checked),
        "evidence_count": checked,
    }


# ---------------------------------------------------------------------------
# Pattern 7 — Oversizing
# ---------------------------------------------------------------------------

def _score_oversizing(trades: list[dict]) -> dict:
    """
    Fraction of buy-side capital allocated to the single largest symbol.
    Score = max(0, (max_fraction - threshold) / (1 - threshold)), capped at 1.
    """
    buys = [t for t in trades if t["side"].lower() == "buy"]
    if not buys:
        return {
            "name": "oversizing",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": 0,
        }

    capital_by_symbol: dict[str, float] = defaultdict(float)
    for t in buys:
        capital_by_symbol[t["symbol"]] += float(t["quantity"]) * float(t["price"])

    total_capital = sum(capital_by_symbol.values())
    if total_capital <= 0:
        return {
            "name": "oversizing",
            "score": 0.0,
            "confidence": "insufficient",
            "evidence_count": len(buys),
        }

    max_fraction = max(capital_by_symbol.values()) / total_capital
    score = max(0.0, (max_fraction - _OVERSIZE_THRESHOLD) / (1.0 - _OVERSIZE_THRESHOLD))
    score = min(score, 1.0)

    return {
        "name": "oversizing",
        "score": round(score, 4),
        "confidence": _confidence(len(buys)),
        "evidence_count": len(buys),
    }


# ---------------------------------------------------------------------------
# Archetype detection
# ---------------------------------------------------------------------------

def _determine_archetype(patterns: list[dict]) -> str:
    """
    Pick the dominant behavioral archetype.
    Requires score >= _HIGH_PATTERN_SCORE and confidence != "insufficient".
    Returns "balanced" when no pattern dominates.
    """
    eligible = [
        (p["name"], p["score"])
        for p in patterns
        if p["confidence"] != "insufficient" and p["score"] >= _HIGH_PATTERN_SCORE
    ]
    if not eligible:
        return "balanced"
    dominant_name = max(eligible, key=lambda x: x[1])[0]
    return ARCHETYPE_MAP.get(dominant_name, "balanced")


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist(conn: sqlite3.Connection, user_id: str, result: dict) -> None:
    import json

    conn.execute(
        """
        INSERT INTO behavioral_model
            (user_id, archetype, patterns, trade_count_basis, model_version, computed_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            result["archetype"],
            json.dumps(result["patterns"]),
            result["trade_count"],
            _MODEL_VERSION,
            result["computed_at"],
        ),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Internal classifier
# ---------------------------------------------------------------------------

def _classify_inner(
    conn: sqlite3.Connection,
    user_id: str,
    fy: str,
    *,
    persist: bool,
) -> dict:
    start, end = _fy_bounds(fy)
    trades = _load_trades(conn, user_id, start, end)

    if len(trades) < _MIN_TRADES:
        return {
            "status": "insufficient_data",
            "min_trades_required": _MIN_TRADES,
            "trade_count": len(trades),
            "user_id": user_id,
            "fy": fy,
        }

    closed, _ = _match_fifo(trades)

    symbols = list({t["symbol"] for t in trades})
    price_cache: dict = {sym: _load_price_series(sym) for sym in symbols}

    ts_list = [_parse_ts(t["trade_ts"]) for t in trades]
    trade_start, trade_end = min(ts_list), max(ts_list)
    nifty = _get_nifty_series(trade_start, trade_end)

    patterns = [
        _score_disposition(closed),
        _score_overtrading(trades, closed),
        _score_fomo_entry(trades, price_cache),
        _score_revenge_trading(trades, closed),
        _score_panic_exit(trades, nifty),
        _score_no_stop(closed, price_cache),
        _score_oversizing(trades),
    ]

    archetype = _determine_archetype(patterns)
    computed_at = datetime.utcnow().isoformat()

    result = {
        "status": "ok",
        "user_id": user_id,
        "fy": fy,
        "trade_count": len(trades),
        "archetype": archetype,
        "patterns": patterns,
        "computed_at": computed_at,
    }

    if persist:
        try:
            _persist(conn, user_id, result)
        except Exception as exc:
            logger.warning("behavioral_clf persist failed: %s", exc)

    return result


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def classify(
    user_id: str,
    fy: str | None = None,
    *,
    conn: sqlite3.Connection | None = None,
    persist: bool = True,
) -> dict:
    """
    Classify behavioral patterns from the user's trade log.

    Parameters
    ----------
    user_id : str
        Supabase user ID.
    fy : str, optional
        Financial year, e.g. "FY2025". Defaults to the current FY.
    conn : sqlite3.Connection, optional
        Inject a DB connection (used by tests to pass an in-memory DB).
    persist : bool
        Write the result to the behavioral_model table (default True).

    Returns
    -------
    dict
        On success: {status, user_id, fy, trade_count, archetype, patterns, computed_at}
        On gate failure: {status: "insufficient_data", min_trades_required, trade_count, user_id, fy}
    """
    fy = fy or _current_fy()
    _conn = conn or _db_conn_local()
    owns_conn = conn is None
    try:
        return _classify_inner(_conn, user_id, fy, persist=persist and owns_conn)
    finally:
        if owns_conn:
            _conn.close()
