"""
P1.7 — Mirror: Bleed Report.

Aggregates outputs from attribution (P1.4), behavioral classifier (P1.5),
and edge finder (P1.6) into a ranked list of bleed items representing
estimated annual drag on returns.

Each bleed item:
  {category, label, estimated_annual_drag_bps, evidence, severity}

Categories:
  charges_drag — transaction cost leakage (from attribution)
  behavioral   — patterns with score >= 0.40 (from classifier)
  edge_leaks   — statistically significant negative segments (from edge finder)
  timing       — negative timing component from attribution

Public interface:
  build_bleed_report(user_id, fy=None, *, attr=None, clf=None, edges=None) -> dict
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

logger = logging.getLogger("stoxy.mirror.bleed_report")

_MIN_TRADES = 20          # P1.7 gate (stricter than P1.4/P1.5/P1.6 gates)
_BEHAVIORAL_THRESHOLD = 0.40

# Heuristic upper-bound drag at score=1.0 for each behavioral pattern, in bps/year.
# These are conservative estimates used for ranking — not precision numbers.
_BEHAVIORAL_DRAG_BPS: dict[str, float] = {
    "disposition_effect": 200.0,   # holding losers longer than winners = large opportunity cost
    "overtrading": 150.0,          # charge accumulation is real and measurable
    "fomo_entry": 100.0,           # buying after a run-up creates negative carry
    "revenge_trading": 120.0,      # emotional entries after losses tend to underperform
    "panic_exit": 150.0,           # selling into down-days + missing the recovery
    "no_stop_discipline": 200.0,   # letting losses run = right tail cut off
    "oversizing": 80.0,            # concentration amplifies vol without lifting expected return
}

_PATTERN_LABELS: dict[str, str] = {
    "disposition_effect": "Disposition Effect",
    "overtrading": "Overtrading Churn",
    "fomo_entry": "FOMO Entry Premium",
    "revenge_trading": "Revenge-Trade Losses",
    "panic_exit": "Panic Exit Leakage",
    "no_stop_discipline": "No-Stop Loss Exposure",
    "oversizing": "Position Oversizing",
}


# ---------------------------------------------------------------------------
# Severity bucketing
# ---------------------------------------------------------------------------

def _severity(drag_bps: float) -> str:
    if drag_bps >= 100:
        return "high"
    elif drag_bps >= 40:
        return "medium"
    return "low"


# ---------------------------------------------------------------------------
# Individual item builders
# ---------------------------------------------------------------------------

def _charges_item(
    components: dict,
    trade_count: int,
    estimated_years: float,
) -> Optional[dict]:
    drag = components.get("charges_drag", 0.0)
    if drag >= 0:
        return None

    # charges_drag is capital-weighted average per position; scale to annual using trades/year
    total_drag_bps = (-drag) * 10000
    trades_per_year = trade_count / max(estimated_years, 0.25)
    annual_drag_bps = min(total_drag_bps * (trades_per_year / max(trade_count, 1)), 500.0)

    return {
        "category": "charges_drag",
        "label": "Transaction Cost Drag",
        "estimated_annual_drag_bps": round(annual_drag_bps, 1),
        "evidence": [
            f"Average charges per trade: {abs(drag) * 100:.3f}% of trade value",
            f"Brokerage + STT + stamp duty + GST across {trade_count} trades",
            "Charges compound silently; each trade subtracts from net realised P&L",
        ],
        "severity": _severity(annual_drag_bps),
    }


def _timing_item(components: dict) -> Optional[dict]:
    timing = components.get("timing", 0.0)
    if timing >= 0:
        return None
    drag_bps = (-timing) * 10000
    return {
        "category": "timing",
        "label": "Capital Timing Drag",
        "estimated_annual_drag_bps": round(drag_bps, 1),
        "evidence": [
            f"Money-timing residual: {timing * 100:.2f}% below the beta + selection baseline",
            "Capital tended to be deployed or redeployed at statistically unfavourable moments",
            "This is the residual after attributing returns to market exposure and stock selection",
        ],
        "severity": _severity(drag_bps),
    }


def _behavioral_items(patterns: list[dict]) -> list[dict]:
    items: list[dict] = []
    for p in patterns:
        if p.get("confidence") == "insufficient":
            continue
        score = p.get("score", 0.0)
        if score < _BEHAVIORAL_THRESHOLD:
            continue
        name = p["name"]
        base_drag = _BEHAVIORAL_DRAG_BPS.get(name, 80.0)
        drag_bps = score * base_drag
        evidence = [
            f"Pattern score: {score:.2f} (detection threshold: {_BEHAVIORAL_THRESHOLD})",
            f"Evidence count: {p.get('evidence_count', 0)} qualifying trades",
            f"Confidence level: {p.get('confidence', 'unknown')}",
        ]
        items.append({
            "category": "behavioral",
            "label": _PATTERN_LABELS.get(name, name.replace("_", " ").title()),
            "estimated_annual_drag_bps": round(drag_bps, 1),
            "evidence": evidence,
            "severity": _severity(drag_bps),
        })
    return items


def _edge_leak_items(significant_segments: list[dict]) -> list[dict]:
    items: list[dict] = []
    for seg in significant_segments:
        if seg.get("direction") != "negative":
            continue
        mean_return_pct = seg.get("mean_return_pct", 0.0)
        drag_bps = (-mean_return_pct) * 100  # mean_return_pct is %, so ×100 = bps
        dim = seg.get("dimension", "")
        val = seg.get("value", "")
        ci_lower = seg.get("ci_lower_pct")
        ci_upper = seg.get("ci_upper_pct")

        evidence = [
            f"Segment: {dim.replace('_', ' ')} = {val}",
            f"Mean return: {mean_return_pct:.2f}%, "
            f"win rate: {seg.get('win_rate', 0) * 100:.0f}%",
            f"Trades in segment: {seg.get('trade_count', 0)} (FDR-corrected, p={seg.get('q_value', 0):.3f})",
        ]
        if ci_lower is not None and ci_upper is not None:
            evidence.append(f"95% bootstrap CI: [{ci_lower:.2f}%, {ci_upper:.2f}%]")

        items.append({
            "category": "edge_leaks",
            "label": f"Negative Edge: {dim.replace('_', ' ').title()} — {val}",
            "estimated_annual_drag_bps": round(drag_bps, 1),
            "evidence": evidence,
            "severity": _severity(drag_bps),
        })
    return items


# ---------------------------------------------------------------------------
# Years estimation (heuristic — used only for annualising charges_drag)
# ---------------------------------------------------------------------------

def _estimate_years(attr: dict) -> float:
    """
    Estimate portfolio history length in years from trade count.
    Indian retail traders average ~50-100 trades/year; use 75 as the midpoint.
    """
    trade_count = attr.get("trade_count", 0)
    if trade_count == 0:
        return 1.0
    return max(trade_count / 75.0, 0.25)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def build_bleed_report(
    user_id: str,
    fy: Optional[str] = None,
    *,
    attr: Optional[dict] = None,
    clf: Optional[dict] = None,
    edges: Optional[dict] = None,
) -> dict:
    """
    Build a ranked bleed-items list from the three Mirror sub-engines.

    Parameters
    ----------
    user_id : Supabase user UUID
    fy      : "FY2025" etc. or None for lifetime
    attr    : pre-computed attribution dict (avoids re-computation)
    clf     : pre-computed behavioral classification dict
    edges   : pre-computed edge finder dict

    Returns
    -------
    {
        status,
        user_id,
        fy,
        trade_count,
        bleed_items,             # list, ranked by estimated_annual_drag_bps desc
        total_estimated_drag_bps,
        positive_edges,          # significant positive segments (what the user does well)
        computed_at,
    }
    """
    from services.mirror.attribution import attribute
    from services.mirror.behavioral_clf import classify
    from services.mirror.edge_finder import find_edges

    if attr is None:
        attr = attribute(user_id, fy)
    if clf is None:
        clf = classify(user_id, fy)
    if edges is None:
        edges = find_edges(user_id, fy)

    trade_count = attr.get("trade_count", 0)
    if trade_count < _MIN_TRADES:
        return {
            "status": "insufficient_data",
            "user_id": user_id,
            "fy": attr.get("fy", "lifetime"),
            "trade_count": trade_count,
            "min_trades_required": _MIN_TRADES,
        }

    items: list[dict] = []
    components = attr.get("components", {})
    estimated_years = _estimate_years(attr)

    # 1. Transaction cost drag (always real — attribution computes it directly)
    charge_item = _charges_item(components, trade_count, estimated_years)
    if charge_item:
        items.append(charge_item)

    # 2. Negative timing component
    timing_item = _timing_item(components)
    if timing_item:
        items.append(timing_item)

    # 3. Behavioral pattern leaks (score >= 0.40)
    if clf.get("status") == "ok":
        items.extend(_behavioral_items(clf.get("patterns", [])))

    # 4. Statistically significant negative edge segments
    if edges.get("status") == "ok":
        items.extend(_edge_leak_items(edges.get("significant_segments", [])))

    items.sort(key=lambda x: x["estimated_annual_drag_bps"], reverse=True)
    total_drag = sum(i["estimated_annual_drag_bps"] for i in items)

    # Collect positive edges separately (what the user does well)
    positive_edges: list[dict] = []
    if edges.get("status") == "ok":
        for seg in edges.get("significant_segments", []):
            if seg.get("direction") == "positive":
                positive_edges.append(seg)

    return {
        "status": "ok",
        "user_id": user_id,
        "fy": attr.get("fy", "lifetime"),
        "trade_count": trade_count,
        "bleed_items": items,
        "total_estimated_drag_bps": round(total_drag, 1),
        "positive_edges": positive_edges,
        "computed_at": datetime.utcnow().isoformat(),
    }
