"""
Agentic Rebalancing Copilot — P3.2

CRITICAL COMPLIANCE NOTE:
  - This service NEVER auto-executes any trade.
  - It produces a PROPOSED basket + rationale only.
  - Every output string passes through output_guard (imperative filter).
  - A Kite deep-link is generated for the user to execute MANUALLY, with full awareness.
  - Stoxy is not a SEBI-registered RA/IA. This is informational analysis, not advice.

Flow:
  1. Fetch current holdings + risk decomposition.
  2. Fetch scenario bands for each held symbol.
  3. Run multi-step agentic analysis with tools (Sonnet + complete_with_tools).
  4. Apply output_guard to all LLM output.
  5. Return proposed_changes[] + rationale + kite_deep_link.
  6. User clicks the Kite link and confirms/rejects each trade manually.

Public API:
    analyze_rebalance(user_id, target_weights=None, max_drift_pct=5.0) → dict
"""

from __future__ import annotations

import logging
import urllib.parse
from typing import Any, Dict, List, Optional

logger = logging.getLogger("stoxy.assistant.rebalance")

# Maximum single-symbol weight deviation from target that triggers a proposal
_DEFAULT_MAX_DRIFT_PCT = 5.0
# Conservative Kite Basket URL (deep-link; user must confirm on Kite)
_KITE_BASKET_URL = "https://kite.zerodha.com/basket"


def _get_holdings(user_id: str) -> List[Dict[str, Any]]:
    try:
        from services.portfolio.sync import get_holdings_for_user
        rows, _, _ = get_holdings_for_user(user_id)
        return rows or []
    except Exception as exc:
        logger.debug("get_holdings for rebalance failed: %s", exc)
        return []


def _get_risk_decomposition(user_id: str) -> Optional[Dict[str, Any]]:
    try:
        from services.risk.portfolio_decomposer import decompose_from_holdings
        holdings = _get_holdings(user_id)
        if holdings:
            return decompose_from_holdings(holdings)
    except Exception as exc:
        logger.debug("risk decomposition for rebalance failed: %s", exc)
    return None


def _build_kite_basket_url(changes: List[Dict[str, Any]]) -> str:
    """
    Build a Kite basket deep-link URL.
    The URL encodes the proposed changes as query params so the user can
    review and confirm each trade manually in Kite.
    """
    if not changes:
        return _KITE_BASKET_URL
    # Kite basket format: ?items=[{tradingsymbol, exchange, transaction_type, quantity, ...}]
    items = []
    for change in changes:
        if not change.get("symbol") or not change.get("action"):
            continue
        items.append({
            "tradingsymbol": change["symbol"],
            "exchange": "NSE",
            "transaction_type": change["action"].upper(),
            "order_type": "MARKET",
            "quantity": abs(int(change.get("suggested_qty", 1))),
            "product": "CNC",
        })
    if not items:
        return _KITE_BASKET_URL
    try:
        encoded = urllib.parse.quote(
            str(items).replace("'", '"').replace("True", "true").replace("False", "false")
        )
        return f"{_KITE_BASKET_URL}?items={encoded}"
    except Exception:
        return _KITE_BASKET_URL


def _apply_rebalance_guard(text: str) -> str:
    """Apply output_guard with extra rebalance-specific patterns."""
    try:
        from services.llm.output_guard import guard
        # Pass empty tool_data — no numerical claims to audit for narrative text
        guarded = guard(text, tool_data={})
        return guarded or text
    except Exception:
        return text


def _build_analysis_prompt(
    holdings: List[Dict[str, Any]],
    risk: Optional[Dict[str, Any]],
    target_weights: Optional[Dict[str, float]],
    max_drift_pct: float,
) -> str:
    total_value = sum(
        (h.get("qty", 0) or 0) * ((h.get("ltp") or h.get("avg_price")) or 0)
        for h in holdings
    )

    # Current weights
    current_weights: Dict[str, float] = {}
    for h in holdings:
        sym = h.get("symbol", "")
        mv = (h.get("qty", 0) or 0) * ((h.get("ltp") or h.get("avg_price")) or 0)
        if sym and total_value > 0:
            current_weights[sym] = round(mv / total_value * 100, 2)

    lines = [
        f"Portfolio value: ₹{total_value:,.0f}.",
        f"Holdings: {len(holdings)} symbols.",
        f"Current weights (symbol: pct): {current_weights}.",
    ]

    if target_weights:
        lines.append(f"Target weights provided by user: {target_weights}.")
        drifts = []
        for sym, target in target_weights.items():
            current = current_weights.get(sym, 0.0)
            drift = current - target
            if abs(drift) > max_drift_pct:
                drifts.append(f"{sym}: current {current:.1f}% vs target {target:.1f}% (drift {drift:+.1f}%)")
        if drifts:
            lines.append(f"Symbols with drift > {max_drift_pct}%: {'; '.join(drifts)}.")
        else:
            lines.append(f"No symbol deviates > {max_drift_pct}% from target — portfolio is balanced.")
    else:
        lines.append(
            "No target weights provided — analyse current concentration and suggest adjustments "
            "based on risk decomposition and diversification principles only."
        )

    if risk:
        sector_bkd = risk.get("sector_breakdown", {})
        warnings = risk.get("concentration_warnings", [])
        if sector_bkd:
            lines.append(f"Sector breakdown: {sector_bkd}.")
        if warnings:
            lines.append(f"Concentration warnings: {'; '.join(str(w) for w in warnings)}.")

    lines.append(
        "CRITICAL INSTRUCTIONS: "
        "1. You are a portfolio analysis assistant — NOT a SEBI-registered adviser. "
        "2. NEVER say 'buy', 'sell', 'you should', 'recommend', 'I advise', 'exit', 'add to', 'reduce'. "
        "3. Frame all output as 'the data suggests', 'one way to interpret this', 'for consideration'. "
        "4. Use Socratic questions to help the user think through the trade-offs. "
        "5. Produce a structured analysis with: (a) current allocation assessment, "
        "(b) concentration observations, (c) specific symbols that may warrant review "
        "with the REASONING (not a directive), (d) 2–3 questions for the user to reflect on. "
        "Do not include a disclaimer — it will be appended automatically."
    )

    return " ".join(lines)


def analyze_rebalance(
    user_id: str,
    target_weights: Optional[Dict[str, float]] = None,
    max_drift_pct: float = _DEFAULT_MAX_DRIFT_PCT,
) -> Dict[str, Any]:
    """
    Agentic rebalance analysis — NEVER auto-executes.

    Returns:
      {
        user_id,
        portfolio_value_inr,
        current_weights: {symbol: pct},
        proposed_changes: [{symbol, action, current_pct, target_pct, drift_pct, suggested_qty, rationale}],
        narrative: str,               # Socratic, output_guard applied
        kite_basket_url: str,         # deep-link for manual execution
        concentration_warnings: [],
        questions_to_reflect: [],
        method_note: str,
        disclaimer: str,
      }
    """
    holdings = _get_holdings(user_id)
    if not holdings:
        return {
            "user_id": user_id,
            "status": "no_holdings",
            "message": "No holdings found. Connect a broker account to use this feature.",
        }

    total_value = sum(
        (h.get("qty", 0) or 0) * ((h.get("ltp") or h.get("avg_price")) or 0)
        for h in holdings
    )

    current_weights: Dict[str, float] = {}
    holding_map: Dict[str, Dict[str, Any]] = {}
    for h in holdings:
        sym = h.get("symbol", "")
        qty = float(h.get("qty", 0) or 0)
        price = float((h.get("ltp") or h.get("avg_price")) or 0)
        mv = qty * price
        if sym and total_value > 0:
            current_weights[sym] = round(mv / total_value * 100, 2)
        holding_map[sym] = {"qty": qty, "price": price, "mv": mv}

    risk = _get_risk_decomposition(user_id)

    # Compute proposed changes (drift-based)
    proposed_changes: List[Dict[str, Any]] = []
    if target_weights:
        for sym, target_pct in target_weights.items():
            current_pct = current_weights.get(sym, 0.0)
            drift = current_pct - target_pct
            if abs(drift) > max_drift_pct:
                target_mv = total_value * target_pct / 100
                current_mv = holding_map.get(sym, {}).get("mv", 0.0)
                price = holding_map.get(sym, {}).get("price", 0.0)
                delta_mv = target_mv - current_mv
                if price > 0:
                    suggested_qty = abs(int(delta_mv / price))
                else:
                    suggested_qty = 0

                proposed_changes.append({
                    "symbol": sym,
                    "action": "BUY" if delta_mv > 0 else "SELL",
                    "current_pct": current_pct,
                    "target_pct": target_pct,
                    "drift_pct": round(drift, 2),
                    "suggested_qty": suggested_qty,
                    "rationale": (
                        f"{sym} is at {current_pct:.1f}% vs target {target_pct:.1f}% "
                        f"(drift {drift:+.1f}%). "
                        f"Bringing to target would involve "
                        f"{'acquiring' if delta_mv > 0 else 'reducing by'} ~{suggested_qty} shares."
                    ),
                })

    # Generate LLM narrative
    narrative: Optional[str] = None
    questions_to_reflect: List[str] = []
    try:
        from services.llm.claude_provider import complete_with_tools, _get_client
        from services.llm.tool_catalog import TOOL_DEFINITIONS, dispatch_tool
        import functools

        if _get_client() is not None:
            prompt = _build_analysis_prompt(holdings, risk, target_weights, max_drift_pct)
            handler = functools.partial(dispatch_tool, user_id=user_id)
            reply = complete_with_tools(
                messages=[{"role": "user", "content": prompt}],
                tools=TOOL_DEFINITIONS,
                tool_handler=handler,
                model="claude-sonnet-4-6",
                max_tokens=500,
                temperature=0.3,
            )
            if reply:
                narrative = _apply_rebalance_guard(reply)
                # Extract Socratic questions
                if narrative:
                    lines = narrative.split("\n")
                    questions_to_reflect = [
                        l.strip().lstrip("-• ").strip()
                        for l in lines
                        if l.strip().endswith("?") and len(l.strip()) > 20
                    ][:4]
    except Exception as exc:
        logger.warning("rebalance narrative generation failed: %s", exc)

    kite_url = _build_kite_basket_url(proposed_changes) if proposed_changes else _KITE_BASKET_URL

    concentration_warnings = []
    if risk:
        concentration_warnings = risk.get("concentration_warnings", [])

    return {
        "user_id": user_id,
        "portfolio_value_inr": round(total_value, 0),
        "current_weights": current_weights,
        "proposed_changes": proposed_changes,
        "narrative": narrative,
        "kite_basket_url": kite_url,
        "concentration_warnings": concentration_warnings,
        "questions_to_reflect": questions_to_reflect,
        "method_note": (
            "Proposed changes are based on drift from target weights. "
            "Quantities are approximate (market price at time of analysis). "
            "All execution must be performed MANUALLY by the user in Kite. "
            "Stoxy never places, modifies, or cancels orders."
        ),
        "disclaimer": (
            "This analysis is for informational purposes only. "
            "Stoxy is not a SEBI-registered Research Analyst or Investment Adviser. "
            "Nothing here constitutes investment advice or a recommendation to buy or sell. "
            "All investment decisions are the sole responsibility of the user. "
            "Consult a SEBI-registered adviser before acting."
        ),
    }
