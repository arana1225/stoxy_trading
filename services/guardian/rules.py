"""
Guardian rule evaluators — P2.1

Each rule returns None (no trigger) or a dict:
  {
    rule_name: str,
    severity: "warning" | "critical",
    context: dict,   # numeric facts for the LLM prompt
  }

Rules:
  revenge_trade       — buy within N minutes after a realized loss on the same symbol
  oversizing          — this symbol now > X% of portfolio book
  concentration_spike — single sector > Y% after this trade
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger("stoxy.guardian.rules")

_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _default_settings() -> Dict[str, Any]:
    return {
        "revenge_trade_window_minutes": 120,
        "oversize_threshold_pct": 30.0,
        "concentration_threshold_pct": 40.0,
        "enabled": 1,
    }


def _load_settings(user_id: str) -> Dict[str, Any]:
    try:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM guardian_settings WHERE user_id = ?", (user_id,)
            ).fetchone()
        finally:
            conn.close()
        if row:
            return dict(row)
    except Exception as exc:
        logger.debug("load_settings(%s) failed: %s", user_id, exc)
    return _default_settings()


# ---------------------------------------------------------------------------
# Rule 1: Revenge trade
# ---------------------------------------------------------------------------

def check_revenge_trade(
    user_id: str,
    symbol: str,
    side: str,
    settings: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Buy within N minutes after a realized loss on the same symbol."""
    if side.upper() != "BUY":
        return None

    cfg = settings or _default_settings()
    window_minutes = int(cfg.get("revenge_trade_window_minutes", 120))
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=window_minutes)).isoformat()

    try:
        conn = _get_conn()
        try:
            # Find any sell of this symbol in the window that resulted in a loss
            row = conn.execute(
                """
                SELECT dj.id, dj.realized_pnl, dj.created_at, dj.outcome_evaluated_at
                FROM decision_journal dj
                WHERE dj.user_id = ? AND dj.symbol = ?
                  AND dj.decision_type = 'sell'
                  AND dj.realized_pnl < 0
                  AND dj.created_at >= ?
                ORDER BY dj.created_at DESC LIMIT 1
                """,
                (user_id, symbol.upper(), cutoff),
            ).fetchone()
        finally:
            conn.close()

        if row is None:
            # Also check user_trade_history for raw sell events (postback sells without a coach session)
            conn = _get_conn()
            try:
                trade_row = conn.execute(
                    """
                    SELECT uth.trade_ts, uth.price, uth.quantity
                    FROM user_trade_history uth
                    WHERE uth.user_id = ? AND uth.symbol = ? AND uth.side = 'SELL'
                      AND uth.trade_ts >= ?
                    ORDER BY uth.trade_ts DESC LIMIT 1
                    """,
                    (user_id, symbol.upper(), cutoff),
                ).fetchone()
            finally:
                conn.close()
            if trade_row is None:
                return None
            # Rough loss heuristic: find prior buy avg cost
            conn = _get_conn()
            try:
                buy_row = conn.execute(
                    """
                    SELECT AVG(price) as avg_buy_price
                    FROM user_trade_history
                    WHERE user_id = ? AND symbol = ? AND side = 'BUY'
                      AND trade_ts < ?
                    """,
                    (user_id, symbol.upper(), trade_row["trade_ts"]),
                ).fetchone()
            finally:
                conn.close()
            if not buy_row or buy_row["avg_buy_price"] is None:
                return None
            sell_price = trade_row["price"]
            avg_cost = buy_row["avg_buy_price"]
            if sell_price >= avg_cost:
                return None
            loss_inr = (avg_cost - sell_price) * trade_row["quantity"]
            minutes_ago = window_minutes  # worst case — within the window
        else:
            loss_inr = abs(row["realized_pnl"] or 0)
            # Compute actual minutes ago
            try:
                ts = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
                minutes_ago = int((datetime.now(timezone.utc) - ts).total_seconds() / 60)
            except Exception:
                minutes_ago = window_minutes

        return {
            "rule_name": "revenge_trade",
            "severity": "warning",
            "context": {
                "symbol": symbol,
                "minutes_since_loss": minutes_ago,
                "loss_inr": round(loss_inr, 2),
                "window_minutes": window_minutes,
            },
        }
    except Exception as exc:
        logger.warning("check_revenge_trade failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Rule 2: Oversizing
# ---------------------------------------------------------------------------

def check_oversizing(
    user_id: str,
    symbol: str,
    new_qty: int,
    new_price: float,
    settings: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """This symbol now > threshold% of portfolio book value after this trade."""
    cfg = settings or _default_settings()
    threshold_pct = float(cfg.get("oversize_threshold_pct", 30.0))

    try:
        from services.portfolio.sync import get_holdings_for_user
        holdings = get_holdings_for_user(user_id) or []
    except Exception as exc:
        logger.debug("check_oversizing: get_holdings_for_user failed: %s", exc)
        return None

    if not holdings:
        return None

    symbol_notional = new_qty * new_price
    # Existing holdings for this symbol
    for h in holdings:
        if h.get("symbol") == symbol.upper():
            existing_qty = h.get("qty", 0) or 0
            existing_ltp = h.get("ltp") or h.get("avg_price") or new_price
            symbol_notional = (existing_qty + new_qty) * existing_ltp
            break

    total_notional = sum(
        (h.get("qty", 0) or 0) * ((h.get("ltp") or h.get("avg_price")) or 0)
        for h in holdings
    ) + new_qty * new_price

    if total_notional <= 0:
        return None

    symbol_pct = (symbol_notional / total_notional) * 100
    if symbol_pct < threshold_pct:
        return None

    return {
        "rule_name": "oversizing",
        "severity": "warning" if symbol_pct < threshold_pct * 1.5 else "critical",
        "context": {
            "symbol": symbol,
            "symbol_pct": round(symbol_pct, 1),
            "threshold_pct": threshold_pct,
            "symbol_notional_inr": round(symbol_notional, 0),
            "total_notional_inr": round(total_notional, 0),
        },
    }


# ---------------------------------------------------------------------------
# Rule 3: Concentration spike
# ---------------------------------------------------------------------------

def check_concentration_spike(
    user_id: str,
    symbol: str,
    new_qty: int,
    new_price: float,
    settings: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Single sector now > threshold% of portfolio after this trade."""
    cfg = settings or _default_settings()
    threshold_pct = float(cfg.get("concentration_threshold_pct", 40.0))

    try:
        from services.portfolio.sync import get_holdings_for_user
        holdings = get_holdings_for_user(user_id) or []
    except Exception as exc:
        logger.debug("check_concentration_spike: holdings failed: %s", exc)
        return None

    if not holdings:
        return None

    try:
        from core.sector_taxonomy import get_sector
        symbol_sector = get_sector(symbol.upper()) or "Unknown"
    except Exception:
        symbol_sector = "Unknown"

    sector_notional: Dict[str, float] = {}
    total_notional = 0.0
    for h in holdings:
        qty = h.get("qty", 0) or 0
        price = h.get("ltp") or h.get("avg_price") or 0
        notional = qty * price
        try:
            sec = get_sector(h.get("symbol", "")) or "Unknown"
        except Exception:
            sec = "Unknown"
        sector_notional[sec] = sector_notional.get(sec, 0) + notional
        total_notional += notional

    # Add new trade
    sector_notional[symbol_sector] = sector_notional.get(symbol_sector, 0) + new_qty * new_price
    total_notional += new_qty * new_price

    if total_notional <= 0:
        return None

    spike_sector: Optional[str] = None
    spike_pct = 0.0
    for sec, notional in sector_notional.items():
        pct = (notional / total_notional) * 100
        if pct >= threshold_pct and pct > spike_pct:
            spike_sector = sec
            spike_pct = pct

    if spike_sector is None:
        return None

    return {
        "rule_name": "concentration_spike",
        "severity": "warning" if spike_pct < threshold_pct * 1.5 else "critical",
        "context": {
            "sector": spike_sector,
            "sector_pct": round(spike_pct, 1),
            "threshold_pct": threshold_pct,
            "symbol": symbol,
        },
    }
