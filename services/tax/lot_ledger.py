"""
Tax Lot Ledger — P2.2

FIFO lot matching from user_trade_history with:
  - Grandfathering (pre-2018-01-31 basis = max(cost, 2018-01-31 close))
  - Corp-action replay (bonus, split, demerger NAV-ratio basis allocation)
    using config/corp_actions_basis_map.yaml
  - FY-versioned results (Indian FY: April 1 → March 31)
  - Per-lot STCG / LTCG classification

Public API:
    build_lot_ledger(user_id, fy=None, persist=True) → dict
    get_lot_ledger(user_id, fy=None) → dict  (read from DB or compute)
    get_tax_summary(user_id, fy=None) → dict
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

logger = logging.getLogger("stoxy.tax.lot_ledger")

_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"
_CORP_MAP_PATH = Path(__file__).parent.parent.parent / "config" / "corp_actions_basis_map.yaml"
_GRANDFATHER_DATE = date(2018, 1, 31)
_LTCG_DAYS = 365
_FY_START_MONTH = 4  # April


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _fy_bounds(fy: Optional[str]) -> Tuple[Optional[date], Optional[date]]:
    """Convert "2024-25" → (2024-04-01, 2025-03-31). None → no bounds."""
    if not fy:
        return None, None
    try:
        start_year = int(fy.split("-")[0])
        return date(start_year, 4, 1), date(start_year + 1, 3, 31)
    except Exception:
        return None, None


def _current_fy() -> str:
    today = date.today()
    if today.month >= _FY_START_MONTH:
        return f"{today.year}-{str(today.year + 1)[-2:]}"
    return f"{today.year - 1}-{str(today.year)[-2:]}"


# ---------------------------------------------------------------------------
# Corp-action map loader
# ---------------------------------------------------------------------------

_corp_map_cache: Optional[Dict[str, List[Dict[str, Any]]]] = None


def _load_corp_map() -> Dict[str, List[Dict[str, Any]]]:
    global _corp_map_cache
    if _corp_map_cache is not None:
        return _corp_map_cache
    try:
        with open(_corp_map_path := _CORP_MAP_PATH) as fh:
            raw = yaml.safe_load(fh) or {}
        _corp_map_cache = {k.upper(): v for k, v in raw.items() if isinstance(v, list)}
    except Exception as exc:
        logger.warning("Could not load corp_actions_basis_map.yaml: %s", exc)
        _corp_map_cache = {}
    return _corp_map_cache


def _apply_corp_actions(
    symbol: str,
    buy_date: date,
    qty: int,
    cost_per_share: float,
) -> Tuple[int, float, bool, str]:
    """
    Apply all corp actions that happened AFTER the buy date for this symbol.
    Returns (adjusted_qty, adjusted_cost_per_share, was_adjusted, note).
    """
    corp_map = _load_corp_map()
    actions = corp_map.get(symbol.upper(), [])
    adjusted = False
    notes: List[str] = []

    for action in sorted(actions, key=lambda a: a.get("ex_date", "1900-01-01")):
        try:
            ex_date = date.fromisoformat(action["ex_date"])
        except Exception:
            continue
        if ex_date <= buy_date:
            continue  # action happened before we bought — not applicable

        atype = action.get("type", "")
        ratio = action.get("ratio", 1)
        basis_note = action.get("basis_note", "")

        if atype == "split":
            qty = qty * ratio
            cost_per_share = cost_per_share / ratio
            adjusted = True
            notes.append(f"{atype}:{ratio} on {ex_date}")

        elif atype == "bonus":
            total_qty = qty * (1 + ratio)
            cost_per_share = (cost_per_share * qty) / total_qty
            qty = total_qty
            adjusted = True
            notes.append(f"bonus 1:{ratio} on {ex_date}")

        elif atype == "demerger":
            nav_ratio = float(action.get("nav_ratio", 1.0))
            if basis_note:
                notes.append(basis_note)
            else:
                cost_per_share = cost_per_share * nav_ratio
                notes.append(f"demerger nav_ratio={nav_ratio} on {ex_date} (parent portion)")
            adjusted = True

    return qty, cost_per_share, adjusted, "; ".join(notes)


def _grandfather_cost(symbol: str, cost_per_share: float, buy_date: date) -> Tuple[float, bool]:
    """
    Grandfathering: if bought before 2018-01-31, cost basis = max(cost, close on 2018-01-31).
    Returns (adjusted_cost, was_grandfathered).
    """
    if buy_date >= _GRANDFATHER_DATE:
        return cost_per_share, False
    # Try to fetch 2018-01-31 close from feature parquet
    try:
        import pandas as pd
        parquet_path = (
            Path(__file__).parent.parent.parent
            / "stocks" / "outputs" / "features"
            / f"{symbol.upper()}_features.parquet"
        )
        if parquet_path.exists():
            df = pd.read_parquet(parquet_path, columns=["date", "close"])
            df["date"] = pd.to_datetime(df["date"])
            # Find closest date on or before 2018-01-31
            cutoff = pd.Timestamp(_GRANDFATHER_DATE)
            subset = df[df["date"] <= cutoff].sort_values("date")
            if not subset.empty:
                fmv = float(subset.iloc[-1]["close"])
                grandfathered_cost = max(cost_per_share, fmv)
                return grandfathered_cost, grandfathered_cost > cost_per_share
    except Exception as exc:
        logger.debug("grandfather_cost(%s) parquet lookup failed: %s", symbol, exc)
    return cost_per_share, False


# ---------------------------------------------------------------------------
# Core FIFO matching
# ---------------------------------------------------------------------------

def _parse_ts(ts: str) -> date:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).date()
    except Exception:
        return datetime.strptime(ts[:10], "%Y-%m-%d").date()


def _match_fifo(
    buys: List[sqlite3.Row],
    sells: List[sqlite3.Row],
) -> List[Dict[str, Any]]:
    """
    FIFO lot matching. Returns a list of closed and open lot dicts.
    Each lot has: symbol, buy_ts, buy_qty, remaining_qty, cost_basis_per_share,
    original_cost, sell_price, sell_ts, realized_pnl, holding_days, ltcg_eligible,
    stcg, corp_action_flag, basis_note.
    """
    # Build mutable buy queue
    buy_queue: List[Dict[str, Any]] = [
        {
            "trade_ts": r["trade_ts"],
            "qty": r["quantity"],
            "remaining": r["quantity"],
            "price": float(r["price"]),
        }
        for r in buys
    ]
    lots: List[Dict[str, Any]] = []

    for sell in sells:
        sell_qty = sell["quantity"]
        sell_price = float(sell["price"])
        sell_ts = sell["trade_ts"]
        sell_date = _parse_ts(sell_ts)

        while sell_qty > 0 and buy_queue:
            head = buy_queue[0]
            if head["remaining"] == 0:
                buy_queue.pop(0)
                continue

            matched = min(head["remaining"], sell_qty)
            buy_date = _parse_ts(head["trade_ts"])

            # Corp action adjustments
            adj_qty, adj_cost, corp_flag, corp_note = _apply_corp_actions(
                sell["symbol"],
                buy_date,
                matched,
                head["price"],
            )
            # Grandfathering
            gf_cost, was_gf = _grandfather_cost(sell["symbol"], adj_cost, buy_date)
            if was_gf:
                corp_note = f"grandfathered:{gf_cost:.2f}; " + corp_note
                corp_flag = True

            holding_days = (sell_date - buy_date).days
            ltcg_eligible = holding_days >= _LTCG_DAYS

            lots.append({
                "lot_open_ts": head["trade_ts"],
                "lot_close_ts": sell_ts,
                "buy_qty": matched,
                "remaining_qty": 0,
                "cost_basis_per_share": gf_cost,
                "original_cost": head["price"],
                "sell_price": sell_price,
                "realized_pnl": (sell_price - gf_cost) * matched,
                "holding_days": holding_days,
                "ltcg_eligible": 1 if ltcg_eligible else 0,
                "stcg": 0 if ltcg_eligible else 1,
                "corp_action_flag": 1 if corp_flag else 0,
                "basis_note": corp_note or None,
            })

            head["remaining"] -= matched
            sell_qty -= matched
            if head["remaining"] == 0:
                buy_queue.pop(0)

    # Remaining open lots
    for head in buy_queue:
        if head["remaining"] <= 0:
            continue
        buy_date = _parse_ts(head["trade_ts"])
        adj_qty, adj_cost, corp_flag, corp_note = _apply_corp_actions(
            "", buy_date, head["remaining"], head["price"]
        )
        gf_cost, was_gf = _grandfather_cost("", adj_cost, buy_date)
        if was_gf:
            corp_note = f"grandfathered:{gf_cost:.2f}; " + corp_note
            corp_flag = True

        lots.append({
            "lot_open_ts": head["trade_ts"],
            "lot_close_ts": None,
            "buy_qty": head["remaining"],
            "remaining_qty": head["remaining"],
            "cost_basis_per_share": gf_cost,
            "original_cost": head["price"],
            "sell_price": None,
            "realized_pnl": None,
            "holding_days": None,
            "ltcg_eligible": 0,
            "stcg": 0,
            "corp_action_flag": 1 if corp_flag else 0,
            "basis_note": corp_note or None,
        })

    return lots


# ---------------------------------------------------------------------------
# Build + persist
# ---------------------------------------------------------------------------

def build_lot_ledger(
    user_id: str,
    fy: Optional[str] = None,
    persist: bool = True,
) -> Dict[str, Any]:
    """
    Build FIFO lot ledger for a user, optionally filtered to a FY.
    If persist=True, writes results to user_tax_lots table.

    Returns:
      {
        user_id, fy,
        lots: [...],
        summary: {
          total_realized_pnl, ltcg_gains, stcg_gains, ltcg_losses, stcg_losses,
          open_lots_count, closed_lots_count,
          manual_review_flags: [str]
        }
      }
    """
    effective_fy = fy or _current_fy()
    fy_start, fy_end = _fy_bounds(effective_fy)

    conn = _get_conn()
    try:
        symbols_rows = conn.execute(
            "SELECT DISTINCT symbol FROM user_trade_history WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    symbols = [r["symbol"] for r in symbols_rows]
    all_lots: List[Dict[str, Any]] = []
    manual_review_flags: List[str] = []

    for symbol in symbols:
        conn = _get_conn()
        try:
            # `side` is stored lowercase ('buy'/'sell') by every writer and the DB
            # CHECK constraint; compare case-insensitively so the FIFO reader never
            # silently returns zero lots (matches xirr.py / performance.py).
            buys = conn.execute(
                "SELECT trade_ts, quantity, price, symbol FROM user_trade_history "
                "WHERE user_id = ? AND symbol = ? AND LOWER(side) = 'buy' ORDER BY trade_ts ASC",
                (user_id, symbol),
            ).fetchall()
            sells = conn.execute(
                "SELECT trade_ts, quantity, price, symbol FROM user_trade_history "
                "WHERE user_id = ? AND symbol = ? AND LOWER(side) = 'sell' ORDER BY trade_ts ASC",
                (user_id, symbol),
            ).fetchall()
        finally:
            conn.close()

        if not buys:
            continue

        lots = _match_fifo(buys, sells)
        for lot in lots:
            # FY filter on closed lots
            if fy_start and lot["lot_close_ts"]:
                close_date = _parse_ts(lot["lot_close_ts"])
                if not (fy_start <= close_date <= (fy_end or date.max)):
                    continue
            lot["symbol"] = symbol
            lot["fy"] = effective_fy
            lot["user_id"] = user_id
            all_lots.append(lot)

        # Check if this symbol's basis_note mentions manual review
        for lot in lots:
            note = lot.get("basis_note") or ""
            if "review with CA" in note.lower() or "manual" in note.lower():
                manual_review_flags.append(f"{symbol}: {note}")

    # Compute summary
    closed = [l for l in all_lots if l["lot_close_ts"]]
    total_pnl = sum(l["realized_pnl"] for l in closed if l["realized_pnl"] is not None)
    ltcg_gains = sum(l["realized_pnl"] for l in closed if l.get("ltcg_eligible") and (l["realized_pnl"] or 0) > 0)
    stcg_gains = sum(l["realized_pnl"] for l in closed if not l.get("ltcg_eligible") and (l["realized_pnl"] or 0) > 0)
    ltcg_losses = sum(l["realized_pnl"] for l in closed if l.get("ltcg_eligible") and (l["realized_pnl"] or 0) < 0)
    stcg_losses = sum(l["realized_pnl"] for l in closed if not l.get("ltcg_eligible") and (l["realized_pnl"] or 0) < 0)

    summary = {
        "total_realized_pnl": round(total_pnl, 2),
        "ltcg_gains": round(ltcg_gains, 2),
        "stcg_gains": round(stcg_gains, 2),
        "ltcg_losses": round(ltcg_losses, 2),
        "stcg_losses": round(stcg_losses, 2),
        "open_lots_count": len([l for l in all_lots if not l["lot_close_ts"]]),
        "closed_lots_count": len(closed),
        "manual_review_flags": manual_review_flags,
    }

    if persist:
        _persist_lots(user_id, all_lots, effective_fy)

    return {
        "user_id": user_id,
        "fy": effective_fy,
        "lots": all_lots,
        "summary": summary,
    }


def _persist_lots(user_id: str, lots: List[Dict[str, Any]], fy: str) -> None:
    """Upsert lots into user_tax_lots (replace FY snapshot)."""
    now = datetime.now(timezone.utc).isoformat()
    conn = _get_conn()
    try:
        # Delete existing lots for this user+fy
        conn.execute(
            "DELETE FROM user_tax_lots WHERE user_id = ? AND fy = ?",
            (user_id, fy),
        )
        for lot in lots:
            conn.execute(
                """
                INSERT INTO user_tax_lots
                    (id, user_id, symbol, lot_open_ts, lot_close_ts,
                     buy_qty, remaining_qty, cost_basis_per_share, original_cost,
                     sell_price, realized_pnl, holding_days,
                     ltcg_eligible, stcg, fy,
                     corp_action_flag, basis_note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()), user_id,
                    lot["symbol"], lot["lot_open_ts"], lot.get("lot_close_ts"),
                    lot["buy_qty"], lot["remaining_qty"],
                    lot["cost_basis_per_share"], lot["original_cost"],
                    lot.get("sell_price"), lot.get("realized_pnl"),
                    lot.get("holding_days"),
                    lot.get("ltcg_eligible", 0), lot.get("stcg", 0),
                    fy, lot.get("corp_action_flag", 0), lot.get("basis_note"),
                    now, now,
                ),
            )
        conn.commit()
        logger.info("Persisted %d lots for user %s FY %s", len(lots), user_id, fy)
    except Exception as exc:
        logger.error("_persist_lots failed: %s", exc)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Read API
# ---------------------------------------------------------------------------

def get_lot_ledger(user_id: str, fy: Optional[str] = None) -> Dict[str, Any]:
    """Read from DB. If not found, compute and persist."""
    effective_fy = fy or _current_fy()
    conn = _get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM user_tax_lots WHERE user_id = ? AND fy = ? ORDER BY lot_open_ts",
            (user_id, effective_fy),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return build_lot_ledger(user_id, fy=effective_fy, persist=True)

    lots = [dict(r) for r in rows]
    closed = [l for l in lots if l["lot_close_ts"]]
    return {
        "user_id": user_id,
        "fy": effective_fy,
        "lots": lots,
        "summary": {
            "total_realized_pnl": round(sum((l["realized_pnl"] or 0) for l in closed), 2),
            "ltcg_gains": round(sum((l["realized_pnl"] or 0) for l in closed if l.get("ltcg_eligible") and (l["realized_pnl"] or 0) > 0), 2),
            "stcg_gains": round(sum((l["realized_pnl"] or 0) for l in closed if not l.get("ltcg_eligible") and (l["realized_pnl"] or 0) > 0), 2),
            "ltcg_losses": round(sum((l["realized_pnl"] or 0) for l in closed if l.get("ltcg_eligible") and (l["realized_pnl"] or 0) < 0), 2),
            "stcg_losses": round(sum((l["realized_pnl"] or 0) for l in closed if not l.get("ltcg_eligible") and (l["realized_pnl"] or 0) < 0), 2),
            "open_lots_count": len([l for l in lots if not l["lot_close_ts"]]),
            "closed_lots_count": len(closed),
            "manual_review_flags": [],
        },
    }


def get_tax_summary(user_id: str, fy: Optional[str] = None) -> Dict[str, Any]:
    """High-level tax summary for the FY — used by harvest recommender and LLM tool."""
    ledger = get_lot_ledger(user_id, fy=fy)
    summary = ledger["summary"]
    # Net LTCG (gains - losses, up to ₹1.25L tax-free)
    net_ltcg = summary["ltcg_gains"] + summary["ltcg_losses"]
    ltcg_taxable = max(0.0, net_ltcg - 125_000)
    net_stcg = summary["stcg_gains"] + summary["stcg_losses"]
    return {
        "user_id": user_id,
        "fy": ledger["fy"],
        "net_ltcg_pnl": round(net_ltcg, 2),
        "ltcg_taxable_amount": round(ltcg_taxable, 2),
        "ltcg_tax_free_headroom": round(max(0, 125_000 - net_ltcg), 2),
        "net_stcg_pnl": round(net_stcg, 2),
        "stcg_tax_estimate": round(max(0, net_stcg) * 0.20, 2),  # 20% flat STCG from Budget 2024
        "total_realized_pnl": summary["total_realized_pnl"],
        "open_lots": summary["open_lots_count"],
        "manual_review_flags": summary["manual_review_flags"],
        "disclaimer": "These are estimates only. Consult a CA for accurate tax liability computation.",
    }
