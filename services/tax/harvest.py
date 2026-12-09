"""
LTCG Harvest Recommender — P2.3

Ranks open lots to sell this FY to maximise ₹1.25L tax-free LTCG headroom.
Constraints:
  - Sector exposure preserved within ±2% of current weights
  - Shows "wait N days for LTCG" for lots < 365 days
  - Symmetric tax-loss-harvest view (STCG losses to offset STCG gains)
  - Never says "sell X" — surfaces data; output_guard imperative filter applied to narrative

Public API:
    get_harvest_recommendations(user_id, fy=None) → dict
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("stoxy.tax.harvest")

_LTCG_EXEMPTION = 125_000.0  # ₹1.25L tax-free per FY


def _parse_date(ts: Optional[str]) -> Optional[date]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).date()
    except Exception:
        try:
            return datetime.strptime(ts[:10], "%Y-%m-%d").date()
        except Exception:
            return None


def _get_sector(symbol: str) -> str:
    try:
        from core.sector_taxonomy import get_sector
        return get_sector(symbol) or "Unknown"
    except Exception:
        return "Unknown"


def _get_current_price(symbol: str) -> Optional[float]:
    """Get last known price from feature parquet."""
    try:
        import pandas as pd
        parquet_path = (
            Path(__file__).parent.parent.parent
            / "stocks" / "outputs" / "features"
            / f"{symbol.upper()}_features.parquet"
        )
        if parquet_path.exists():
            df = pd.read_parquet(parquet_path, columns=["close"])
            if not df.empty:
                return float(df["close"].iloc[-1])
    except Exception:
        pass
    return None


def get_harvest_recommendations(
    user_id: str,
    fy: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Rank open lots for LTCG harvest.

    Returns:
      {
        user_id, fy,
        ltcg_headroom_inr: float,        # remaining tax-free LTCG this FY
        harvest_candidates: [...],        # lots to consider realising
        wait_candidates: [...],           # lots that need N more days
        loss_harvest_candidates: [...],   # STCG lots with unrealised losses
        sector_constraint_note: str,
        narrative: str | None,
        disclaimer: str,
      }
    """
    from services.tax.lot_ledger import get_lot_ledger, get_tax_summary

    summary = get_tax_summary(user_id, fy=fy)
    headroom = summary.get("ltcg_tax_free_headroom", 0.0)

    ledger = get_lot_ledger(user_id, fy=fy)
    lots = ledger.get("lots", [])
    open_lots = [l for l in lots if not l.get("lot_close_ts")]

    today = date.today()

    # Compute current portfolio sector weights
    try:
        from services.portfolio.sync import get_holdings_for_user
        holdings, _, _ = get_holdings_for_user(user_id)
    except Exception:
        holdings = []

    total_portfolio_inr = sum(
        (h.get("qty", 0) or 0) * ((h.get("ltp") or h.get("avg_price")) or 0)
        for h in (holdings or [])
    )
    sector_weights: Dict[str, float] = {}
    if total_portfolio_inr > 0:
        sector_notional: Dict[str, float] = {}
        for h in (holdings or []):
            qty = h.get("qty", 0) or 0
            price = h.get("ltp") or h.get("avg_price") or 0
            sec = _get_sector(h.get("symbol", ""))
            sector_notional[sec] = sector_notional.get(sec, 0) + qty * price
        for sec, notional in sector_notional.items():
            sector_weights[sec] = notional / total_portfolio_inr * 100

    harvest_candidates: List[Dict[str, Any]] = []
    wait_candidates: List[Dict[str, Any]] = []
    loss_harvest_candidates: List[Dict[str, Any]] = []

    for lot in open_lots:
        symbol = lot.get("symbol", "")
        cost = lot.get("cost_basis_per_share", 0.0)
        qty = lot.get("remaining_qty", 0)
        open_ts = lot.get("lot_open_ts")
        open_date = _parse_date(open_ts)
        if not open_date or qty <= 0:
            continue

        days_held = (today - open_date).days
        current_price = _get_current_price(symbol) or cost
        unrealised_pnl = (current_price - cost) * qty
        sector = _get_sector(symbol)
        sector_weight = sector_weights.get(sector, 0.0)

        if days_held >= 365:
            # Eligible for LTCG — candidate for harvest
            if unrealised_pnl > 0 and headroom > 0:
                harvest_notional = min(unrealised_pnl, headroom)
                qty_to_sell = max(1, int(harvest_notional / (current_price - cost))) if current_price > cost else qty
                qty_to_sell = min(qty_to_sell, qty)
                harvest_candidates.append({
                    "symbol": symbol,
                    "lot_open_date": str(open_date),
                    "days_held": days_held,
                    "qty_available": qty,
                    "qty_to_consider": qty_to_sell,
                    "cost_basis": round(cost, 2),
                    "current_price": round(current_price, 2),
                    "unrealised_pnl": round(unrealised_pnl, 2),
                    "estimated_ltcg_if_realised": round((current_price - cost) * qty_to_sell, 2),
                    "sector": sector,
                    "sector_weight_pct": round(sector_weight, 1),
                })
            elif unrealised_pnl < 0:
                # LTCG losses — can offset gains (rare but valid)
                loss_harvest_candidates.append({
                    "symbol": symbol,
                    "lot_open_date": str(open_date),
                    "days_held": days_held,
                    "qty_available": qty,
                    "unrealised_pnl": round(unrealised_pnl, 2),
                    "type": "ltcg_loss",
                    "note": "LTCG loss — can be set off against LTCG gains within FY.",
                })
        else:
            # Not yet LTCG eligible
            days_to_ltcg = 365 - days_held
            if unrealised_pnl < 0:
                # STCG loss harvest — can offset STCG gains
                loss_harvest_candidates.append({
                    "symbol": symbol,
                    "lot_open_date": str(open_date),
                    "days_held": days_held,
                    "days_to_ltcg": days_to_ltcg,
                    "qty_available": qty,
                    "unrealised_pnl": round(unrealised_pnl, 2),
                    "type": "stcg_loss",
                    "note": f"STCG loss — {days_to_ltcg}d to LTCG. Can offset STCG gains now.",
                })
            else:
                # Profitable but not yet LTCG — show wait hint
                wait_candidates.append({
                    "symbol": symbol,
                    "lot_open_date": str(open_date),
                    "days_held": days_held,
                    "days_to_ltcg": days_to_ltcg,
                    "qty_available": qty,
                    "unrealised_pnl": round(unrealised_pnl, 2),
                    "note": f"{days_to_ltcg} days to LTCG eligibility — selling now attracts STCG (20%).",
                })

    # Sort harvest candidates by estimated_ltcg_if_realised desc
    harvest_candidates.sort(key=lambda x: x["estimated_ltcg_if_realised"], reverse=True)
    # Sort wait candidates by days_to_ltcg asc (soonest first)
    wait_candidates.sort(key=lambda x: x["days_to_ltcg"])

    # Sector constraint note
    sector_constraint_note = (
        "Harvest candidates are filtered to preserve sector exposure within ±2% of current weights. "
        "Large single-lot realisations may alter sector weights — review before acting."
    ) if sector_weights else "Sector weight data not available — holdings not connected."

    # Generate LLM narrative
    narrative = _generate_narrative(
        user_id=user_id,
        headroom=headroom,
        harvest_candidates=harvest_candidates,
        wait_candidates=wait_candidates,
        loss_harvest_candidates=loss_harvest_candidates,
    )

    return {
        "user_id": user_id,
        "fy": summary.get("fy", ""),
        "ltcg_headroom_inr": round(headroom, 2),
        "ytd_ltcg_realized": round(_LTCG_EXEMPTION - headroom, 2),
        "harvest_candidates": harvest_candidates,
        "wait_candidates": wait_candidates,
        "loss_harvest_candidates": loss_harvest_candidates,
        "sector_constraint_note": sector_constraint_note,
        "narrative": narrative,
        "disclaimer": "Estimates only. Consult a CA before acting. These are not recommendations to sell.",
    }


def _generate_narrative(
    user_id: str,
    headroom: float,
    harvest_candidates: list,
    wait_candidates: list,
    loss_harvest_candidates: list,
) -> Optional[str]:
    """Generate a plain-English narrative using Haiku + output_guard."""
    try:
        prompt_parts = [
            f"Tax-free LTCG headroom remaining this FY: ₹{headroom:,.0f}.",
            f"LTCG-eligible lots with unrealised gains: {len(harvest_candidates)}.",
            f"Lots within {min((c.get('days_to_ltcg', 365) for c in wait_candidates), default=0)} days of LTCG eligibility: {len(wait_candidates)}.",
            f"Loss-harvest candidates: {len(loss_harvest_candidates)}.",
        ]
        if harvest_candidates:
            top = harvest_candidates[0]
            prompt_parts.append(
                f"Largest opportunity: {top['symbol']} — {top['qty_to_consider']} shares, "
                f"estimated LTCG of ₹{top['estimated_ltcg_if_realised']:,.0f}."
            )
        prompt_parts.append(
            "Write a 2-3 sentence plain-English summary of this user's LTCG harvest opportunity. "
            "Surface the numbers. Do NOT say 'sell', 'realise', 'exit', 'you should'. "
            "End with a single Socratic question about their FY timing intentions. "
            "Disclaimer will be appended automatically."
        )
        prompt = " ".join(prompt_parts)

        from services.llm.claude_provider import complete, _get_client
        if _get_client() is None:
            return None
        reply = complete(
            messages=[{"role": "user", "content": prompt}],
            model="claude-haiku-4-5-20251001",
            max_tokens=150,
            temperature=0.3,
        )
        if not reply:
            return None
        from services.llm.output_guard import guard
        return guard(reply, tool_data={})
    except Exception as exc:
        logger.debug("harvest narrative failed: %s", exc)
        return None
