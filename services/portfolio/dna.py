"""
Portfolio DNA
-------------
Two lightweight helpers that surface the "character" of a connected portfolio:

  compose_one_line(facts)  → str
      One-sentence plain-language description of the portfolio. Calls the LLM
      with a strict no-advice prompt; falls back to a deterministic template
      when the LLM is unavailable; routes all output through the output guard.

  three_things(overview)   → list[dict]
      Top-3 scored "things to look at", each {type, severity, text, href}.
      Fully deterministic — no LLM call.
"""

from __future__ import annotations

from typing import Any, Optional

from services.llm.claude_provider import complete
from services.llm.output_guard import guard


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _severity(score: float) -> str:
    if score >= 0.66:
        return "high"
    if score >= 0.33:
        return "med"
    return "low"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compose_one_line(facts: dict) -> str:
    """
    Return a single plain-language sentence describing the portfolio's character.

    Calls the LLM (max_tokens=80, temperature=0.3).  If the LLM is unavailable
    or returns an empty string, builds a deterministic template instead.
    The final text is always routed through the output guard.

    Args:
        facts: dict with optional keys:
            top_sector         str | None
            top_sector_pct     float
            cap_tilt           str | None   e.g. "small-cap-heavy"
            top_risk_contributor str | None
            biggest_loser      str | None
            effective_n        float
            n_positions        int
    """
    top_sector: Optional[str] = facts.get("top_sector")
    top_sector_pct: float = facts.get("top_sector_pct", 0.0)
    cap_tilt: Optional[str] = facts.get("cap_tilt")
    top_risk: Optional[str] = facts.get("top_risk_contributor")
    biggest_loser: Optional[str] = facts.get("biggest_loser")
    n_positions: int = facts.get("n_positions", 0)

    prompt_parts = ["You are describing a stock portfolio in a single factual sentence."]
    prompt_parts.append("Rules: no advice, no buy/sell/hold, no recommendations.")
    prompt_parts.append("Output: exactly one sentence (under 30 words), factual description of portfolio character.")
    prompt_parts.append("\nPortfolio characteristics:")
    if cap_tilt:
        prompt_parts.append(f"- Market-cap tilt: {cap_tilt}")
    if n_positions:
        prompt_parts.append(f"- Number of holdings: {n_positions}")
    if top_sector:
        prompt_parts.append(f"- Largest sector: {top_sector} ({top_sector_pct:.0f}% of value)")
    if top_risk:
        prompt_parts.append(f"- Top risk contributor: {top_risk}")
    if biggest_loser:
        prompt_parts.append(f"- Biggest drag: {biggest_loser}")
    # NOTE: effective_n is intentionally NOT surfaced in the one-liner. The
    # Diversification card owns that precise number; echoing a rounded copy here
    # produced a visible "5.2 vs 5.25" drift across surfaces (GAP 8).
    prompt = "\n".join(prompt_parts)

    llm_result: Optional[str] = complete(prompt, max_tokens=80, temperature=0.3)

    if not llm_result:
        # Deterministic fallback
        text = f"A {cap_tilt or 'mixed'} portfolio of {n_positions} holdings"
        if top_sector:
            text += f", concentrated in {top_sector} ({top_sector_pct:.0f}% of value)"
        if top_risk:
            text += f"; {top_risk} drives the most risk"
        text += "."
        llm_result = None  # signal to guard that we are using template
        return guard(text, {}, context="portfolio_dna")

    return guard(llm_result, {}, context="portfolio_dna")


def three_things(overview: dict) -> list[dict]:
    """
    Return the top-3 scored "things to look at" for the portfolio.

    Each item: {type: str, severity: str, text: str, href: str}
    severity ∈ {"high", "med", "low"}

    Candidates evaluated (all .get() guarded):
      - concentration  largest single-position weight
      - loser          most underwater holding
      - guardian       first active guardian alert
      - tax            nearest tax action (from overview["tax_action"], Axis-B gated)
      - event          first upcoming calendar event

    Items are sorted by score descending and capped at 3.
    Returns [] if no candidates score above 0.
    """
    candidates: list[dict] = []

    # ------------------------------------------------------------------
    # Candidate: concentration
    # ------------------------------------------------------------------
    positions_detail: list[dict] = (
        (overview.get("health") or {})
        .get("positions_detail") or []
    )
    if positions_detail:
        max_pos = max(positions_detail, key=lambda p: p.get("weight_pct", 0.0))
        max_weight: float = max_pos.get("weight_pct", 0.0)
        sym: str = max_pos.get("symbol", "")
        if max_weight > 10:
            score = _clamp((max_weight - 10) / 40, 0.0, 1.0)
            candidates.append({
                "type": "concentration",
                "score": score,
                "severity": _severity(score),
                "text": f"{sym} is {max_weight:.1f}% of your portfolio",
                "href": "#composition",
            })

    # ------------------------------------------------------------------
    # Candidate: loser
    # ------------------------------------------------------------------
    holdings_summary: list[dict] = overview.get("holdings_summary") or []
    if holdings_summary:
        losers = [h for h in holdings_summary if (h.get("pnl_pct") or 0.0) < 0]
        if losers:
            worst = min(losers, key=lambda h: h.get("pnl_pct", 0.0))
            pnl_pct: float = worst.get("pnl_pct", 0.0)
            loser_sym: str = worst.get("symbol", "")
            score = _clamp(-pnl_pct / 50, 0.0, 1.0)
            candidates.append({
                "type": "loser",
                "score": score,
                "severity": _severity(score),
                "text": f"{loser_sym} is down {abs(pnl_pct):.0f}% — a top drag",
                "href": f"/portfolio/{loser_sym}",
            })

    # ------------------------------------------------------------------
    # Candidate: guardian alert
    # ------------------------------------------------------------------
    guardian_alerts: list[dict] = overview.get("guardian_alerts") or []
    if guardian_alerts:
        first_alert: dict = guardian_alerts[0]
        msg: str = (first_alert.get("intervention_message") or "")[:90]
        score = 0.7
        candidates.append({
            "type": "guardian",
            "score": score,
            "severity": _severity(score),
            "text": msg,
            "href": "#attention",
        })

    # ------------------------------------------------------------------
    # Candidate: nearest tax action (LTCG crossover / harvest window)
    # Fed from overview["tax_action"] (Axis-B gated upstream). Kept in the med
    # band — a tax deadline is worth surfacing but never outranks a real
    # high-severity breach (concentration / large loss / guardian).
    # ------------------------------------------------------------------
    tax_action: dict = overview.get("tax_action") or {}
    tax_text: str = (tax_action.get("text") or "").strip()
    if tax_text:
        days = tax_action.get("days_to_ltcg")
        if isinstance(days, (int, float)):
            # nearer deadline → higher urgency, capped inside the med band
            score = _clamp(0.35 + (30 - min(max(days, 0), 30)) / 30 * 0.30, 0.35, 0.65)
        else:
            score = 0.45
        candidates.append({
            "type": "tax",
            "score": score,
            "severity": _severity(score),
            "text": tax_text,
            "href": tax_action.get("href") or "#attention",
        })

    # ------------------------------------------------------------------
    # Candidate: upcoming event
    # ------------------------------------------------------------------
    events_payload: dict = overview.get("events") or {}
    event_list: list[dict] = events_payload.get("events") or []
    if event_list:
        first_event: dict = event_list[0]
        event_sym: str = first_event.get("symbol", "")
        event_type: str = first_event.get("event_type", "Event")
        event_date: str = first_event.get("date", "")
        text_parts = [f"{event_sym}: {event_type}"]
        if event_date:
            text_parts.append(f"on {event_date}")
        score = 0.4
        candidates.append({
            "type": "event",
            "score": score,
            "severity": _severity(score),
            "text": " ".join(text_parts),
            "href": "#attention",
        })

    # Sort descending by score, cap at 3
    candidates.sort(key=lambda c: c["score"], reverse=True)
    top3 = candidates[:3]

    # Strip internal score key before returning
    return [
        {k: v for k, v in item.items() if k != "score"}
        for item in top3
    ]
