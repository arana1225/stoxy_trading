"""
Holding-period of OPEN positions, as-of today — Z20.

When a user asks "if I sell MPL, is the loss STCL or LTCL?", Stoxy already holds
the buy dates (user_trade_history → FIFO lots) and must COMPUTE the answer instead
of asking the user for the holding period.

This is pure factual decision-support DATA, not a verdict: it states the earliest
*remaining* open-lot buy date, how long it has been held as-of today, and whether a
sale today would fall under short-term (< 365 days) or long-term (>= 365 days)
capital gains — using the identical `(today - open_date).days >= _LTCG_DAYS` rule
the harvest recommender uses (services/tax/harvest.py). It never says "you should
sell".

FIFO is computed across ALL financial years (an open lot frequently predates the
current FY), via build_lot_ledger(fy=None, persist=False).

Public API:
    compute_open_lot_holding(user_id, symbol, today=None) -> dict
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, List, Optional

from services.tax.lot_ledger import _LTCG_DAYS, _parse_ts, build_lot_ledger

logger = logging.getLogger("stoxy.tax.holding_period")


def _term(days_held: int) -> str:
    """Short-term (< 365d) vs long-term (>= 365d), matching the LTCG threshold."""
    return "long" if days_held >= _LTCG_DAYS else "short"


def compute_open_lot_holding(
    user_id: str,
    symbol: str,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Holding-period status of the user's OPEN position in ``symbol`` as-of today.

    Returns one of:
      {"status": "not_held", "symbol", "reason"}        — no open lot for this symbol
      {"status": "ok", "symbol",
       "earliest_buy_date",        # ISO date of the oldest *remaining* open lot
       "days_held", "months_held",
       "term_if_sold_today",       # "short" | "long"
       "gain_class_if_sold_today", # "STCG" | "LTCG"
       "loss_class_if_sold_today", # "STCL" | "LTCL"
       "days_to_ltcg",             # 0 once long-term
       "total_open_qty",
       "open_lots": [{buy_date, qty, days_held, term}],
       "disclaimer"}
      {"status": "error", "symbol", "reason"}
    """
    sym = (symbol or "").upper().strip()
    if not sym:
        return {"status": "error", "symbol": symbol, "reason": "No symbol provided."}

    ref_today = today or date.today()

    try:
        # fy=None → FIFO over the user's entire trade history, so open lots opened
        # in a prior FY are included. persist=False keeps this read-only.
        ledger = build_lot_ledger(user_id, fy=None, persist=False)
    except Exception as exc:  # degrade honestly — never fabricate a holding period
        logger.warning("compute_open_lot_holding(%s, %s) ledger failed: %s", user_id, sym, exc)
        return {"status": "error", "symbol": sym, "reason": "Could not read trade history."}

    open_lots_raw = [
        l for l in ledger.get("lots", [])
        if not l.get("lot_close_ts")
        and (l.get("symbol") or "").upper() == sym
        and (l.get("remaining_qty") or 0) > 0
    ]

    if not open_lots_raw:
        return {
            "status": "not_held",
            "symbol": sym,
            "reason": f"No open position in {sym} found in your trade history.",
        }

    open_lots: List[Dict[str, Any]] = []
    for lot in open_lots_raw:
        open_date = _parse_ts(lot["lot_open_ts"])
        days_held = (ref_today - open_date).days
        open_lots.append({
            "buy_date": open_date.isoformat(),
            "qty": lot.get("remaining_qty"),
            "days_held": days_held,
            "term": _term(days_held),
        })

    open_lots.sort(key=lambda x: x["buy_date"])  # earliest remaining lot first
    earliest = open_lots[0]
    days_held = earliest["days_held"]
    term = _term(days_held)
    total_open_qty = sum((l["qty"] or 0) for l in open_lots)

    return {
        "status": "ok",
        "symbol": sym,
        "earliest_buy_date": earliest["buy_date"],
        "days_held": days_held,
        "months_held": round(days_held / 30.44, 1),
        "term_if_sold_today": term,
        "gain_class_if_sold_today": "LTCG" if term == "long" else "STCG",
        "loss_class_if_sold_today": "LTCL" if term == "long" else "STCL",
        "days_to_ltcg": max(0, _LTCG_DAYS - days_held),
        "total_open_qty": total_open_qty,
        "open_lots": open_lots,
        "disclaimer": (
            "Holding-period data computed from your recorded trades. Estimates only; "
            "corporate actions and broker records may affect the exact acquisition date. "
            "Consult a CA for tax filing."
        ),
    }
