"""
P1.7 — Mirror: LLM Narrative Generator.

Generates a Socratic 2–4 paragraph audit narrative from the bleed report,
behavioral archetype, and top patterns. Output is passed through output_guard
before being returned or persisted.

Tone contract:
  - Surfaces data as observations, not verdicts
  - Asks questions rather than giving directives
  - Never says "you should stop doing X" or uses buy/sell/invest language
  - Ends with one open question to invite reflection

Public interface:
  generate_narrative(bleed, clf, edges, *, context="mirror") -> str
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

logger = logging.getLogger("stoxy.mirror.narrative")

_MIRROR_SYSTEM_SUFFIX = (
    "You are writing a Mirror audit — a factual, Socratic reflection for an Indian retail investor. "
    "Tone: calm, data-grounded, never prescriptive. "
    "Use only these verbs to characterise patterns: 'shows', 'appears', 'suggests', 'reflects', 'indicates'. "
    "Never use: buy, sell, invest, recommend, should, must, will. "
    "Surface patterns as observations, not verdicts. "
    "If there are positive edges, acknowledge them before discussing the leaks. "
    "End with exactly one open question that invites the investor to reflect on their own reasoning — "
    "not a rhetorical question; a genuinely curious one. "
    "Write 2–4 paragraphs. No bullet points. No headers. No emoji."
)

_FALLBACK_NARRATIVE = (
    "Your trade history contains several patterns worth examining closely. "
    "Transaction costs have accumulated over the period — this is a consistent, "
    "measurable drag that compounds across every trade regardless of outcome. "
    "The data also shows some recurring timing and behavioral tendencies that appear "
    "in the figures above; whether these reflect deliberate strategy or habitual "
    "reactions is a question only you can answer from the inside. "
    "Looking at this data as a whole, what does it reveal about the gap between "
    "the decisions you intended to make and the ones the record shows you actually made?"
)


def _build_prompt(bleed: dict, clf: dict, edges: dict) -> str:
    lines = ["## Mirror Audit Data\n"]

    fy = bleed.get("fy", "lifetime")
    trade_count = bleed.get("trade_count", 0)
    total_drag = bleed.get("total_estimated_drag_bps", 0.0)
    lines.append(
        f"Period: {fy} | Trades: {trade_count} | "
        f"Estimated total annual drag: {total_drag:.0f} bps\n"
    )

    # Top bleed items (cap at 5 for prompt length)
    items = bleed.get("bleed_items", [])
    if items:
        lines.append("### Bleed items (ranked by drag, highest first)")
        for item in items[:5]:
            lines.append(
                f"- [{item['severity'].upper()}] {item['label']}: "
                f"{item['estimated_annual_drag_bps']:.0f} bps/year. "
                + "; ".join(item.get("evidence", [])[:2])
            )
        lines.append("")

    # Behavioral archetype and top patterns
    if clf.get("status") == "ok":
        archetype = clf.get("archetype", "balanced")
        patterns = clf.get("patterns", [])
        top_patterns = sorted(
            [p for p in patterns if p.get("confidence") != "insufficient"],
            key=lambda p: p.get("score", 0),
            reverse=True,
        )[:3]
        lines.append(f"### Behavioral archetype: {archetype}")
        for p in top_patterns:
            lines.append(
                f"- {p['name'].replace('_', ' ').title()}: "
                f"score={p['score']:.2f}, evidence={p.get('evidence_count', 0)} trades"
            )
        lines.append("")

    # Positive hidden edges
    positive = bleed.get("positive_edges", [])
    if positive:
        lines.append("### Hidden strengths (statistically significant positive edges)")
        for seg in positive[:3]:
            lines.append(
                f"- {seg.get('dimension', '')}={seg.get('value', '')}: "
                f"mean return {seg.get('mean_return_pct', 0):.2f}%, "
                f"win rate {seg.get('win_rate', 0) * 100:.0f}%, "
                f"n={seg.get('trade_count', 0)}"
            )
        lines.append("")

    # Worst negative edge
    neg_segs = [
        s for s in edges.get("significant_segments", [])
        if s.get("direction") == "negative"
    ]
    if neg_segs:
        worst = neg_segs[0]
        lines.append("### Worst hidden leak (largest negative edge)")
        lines.append(
            f"- {worst.get('dimension', '')}={worst.get('value', '')}: "
            f"mean return {worst.get('mean_return_pct', 0):.2f}%, "
            f"win rate {worst.get('win_rate', 0) * 100:.0f}%, "
            f"n={worst.get('trade_count', 0)}, "
            f"p={worst.get('q_value', 0):.3f} (BH-corrected)"
        )
        lines.append("")

    lines.append(
        "## Task\n"
        "Write a 2–4 paragraph Socratic Mirror narrative for this investor. "
        "Surface the data as calm observations. "
        "Do not prescribe action. "
        "Acknowledge any strengths before discussing leaks. "
        "End with one open, genuinely curious question."
    )

    return "\n".join(lines)


def generate_narrative(
    bleed: dict,
    clf: dict,
    edges: dict,
    *,
    context: str = "mirror",
) -> str:
    """
    Generate a Socratic LLM narrative for the Mirror report.

    Returns a guarded, disclaimer-appended narrative string.
    Falls back to _FALLBACK_NARRATIVE if the LLM is unavailable or
    if output-guard blocks both the primary and regenerated response.
    """
    try:
        from services.llm.claude_provider import complete
        from services.llm.output_guard import guard
    except ImportError:
        logger.warning("LLM dependencies unavailable — returning fallback narrative")
        return _FALLBACK_NARRATIVE

    prompt = _build_prompt(bleed, clf, edges)

    # Numeric grounding data passed to output_guard for numerical audit
    tool_data: dict = {
        "total_drag_bps": bleed.get("total_estimated_drag_bps", 0),
        "trade_count": bleed.get("trade_count", 0),
        "bleed_items": bleed.get("bleed_items", []),
        "positive_edges": bleed.get("positive_edges", []),
    }

    def _call() -> Optional[str]:
        return complete(
            prompt,
            system_suffix=_MIRROR_SYSTEM_SUFFIX,
            max_tokens=600,
            temperature=0.3,
        )

    raw = _call()
    if raw is None:
        logger.warning("LLM returned None — returning fallback narrative")
        return _FALLBACK_NARRATIVE

    guarded = guard(
        raw,
        tool_data=tool_data,
        regenerate_fn=_call,
        context=context,
    )
    return guarded
