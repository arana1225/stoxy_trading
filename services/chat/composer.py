"""Phase 3 — Chat Composer.

Assembles a grounded, compliant answer from:
  - retrieval_context: {signal_rows, doc_chunks} from the retrieval dispatcher
  - intent_result: ChatIntent (freshness, scope, tickers)
  - portfolio_context: user's holdings (injected into compose prompt ONLY, never retrieval)

Architecture (§3.5 + §3.9 + §3.10):
  1. Build a context block from signal_rows + doc_chunks (relevance-gated, §3.9)
  2. Assemble a compose prompt with the context
  3. Call Claude Sonnet via claude_provider.complete()
  4. Route the draft through output_guard (the single compliance chokepoint)
  5. Return the guarded answer

Two structural invariants (never violate):
  1. Every answer exits through output_guard (grounding + SEBI advice + disclaimer).
  2. Portfolio data may appear in the compose prompt but NEVER in retrieval calls.

§3.9 signal restraint rules:
  - Only surface dimensions the question needs (relevance-gate, not all-5-always)
  - Default is synthesized prose — full 5-dim card is a UI progressive-disclosure feature
  - Synthesize conflicts rather than dumping contradictory scores
  - Never surface raw N/10 scores unless explicitly requested

§3.10 graceful degradation:
  - Signal outage → synthesize from doc_chunks / fundamentals — never announce the gap
  - Genuinely empty (no fresh data) → pivot to what IS available; ask one clarifying question
  - Never fabricate; never present stale-as-current

Public API
----------
    compose_answer(query, retrieval_context, intent_result, user_id,
                   portfolio_context=None) -> str
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Optional

logger = logging.getLogger("stoxy.chat.composer")

# ---------------------------------------------------------------------------
# System prompt for the compose step
# ---------------------------------------------------------------------------

_COMPOSE_SYSTEM = (
    "You are Stoxy, an AI decision-support assistant for Indian retail investors.\n\n"
    "## Your role\n"
    "Surface data and analysis to help investors understand a stock, market context, "
    "or their portfolio. You are Socratic — reflect data back, never prescribe.\n\n"
    "## Tone\n"
    "Plain language. One synthesized insight first. If the user asks about risk or "
    "concern, validate the emotion and then give the data view. End with one open "
    "question that prompts the user's own reflection.\n\n"
    "## Grounding rules\n"
    "- Every factual claim must come from the <context> block provided.\n"
    "- Cite sources inline as [src:source_id]. Do not invent source IDs.\n"
    "- If no relevant data is in <context>, say 'I don't have fresh data on that "
    "right now' and pivot to what you do have.\n\n"
    "## Signal restraint (§3.9 — signals are scaffolding, not output)\n"
    "- Surface only the dimensions the question asks about. "
    "  If asked 'is it overvalued?', centre on valuation — not all 5 dims.\n"
    "- Default is synthesized prose. The full 5-dim card is shown via the UI — "
    "  do NOT dump a raw scoreboard in your response.\n"
    "- Synthesize conflicts: if momentum and valuation disagree, name the tension "
    "  in one sentence rather than listing raw numbers.\n\n"
    "## Graceful degradation (§3.10)\n"
    "- If signals are missing or stale, synthesize from filings, fundamentals, "
    "  and news instead. Do NOT announce the signal gap.\n"
    "- If genuinely nothing is available, pivot to related context or ask one "
    "  clarifying question. Never say 'I cannot answer' — always give something.\n\n"
    "## Strict rules\n"
    "- Never say: buy, sell, invest, enter, exit, add, reduce, you should, "
    "  I recommend, place an order, take a position.\n"
    "- Never guarantee a return or price target.\n"
    "- If the model returned NO_TRADE, surface that honestly — don't reframe it.\n"
    "- A one-sentence disclaimer is appended automatically. Do not add your own.\n"
)


# ---------------------------------------------------------------------------
# Context block builders
# ---------------------------------------------------------------------------

def _signal_context_block(signal_rows: list[dict], query: str) -> str:
    """Build a compact context block from signal rows.

    Relevance-gates dimensions: only includes dims whose label appears in the
    query or all dims if the query is a general 'how is X doing' type.
    """
    if not signal_rows:
        return ""

    # Group by symbol
    by_symbol: dict[str, list[dict]] = {}
    for row in signal_rows:
        by_symbol.setdefault(row["symbol"], []).append(row)

    lines = []
    q_lower = query.lower()

    # Relevance words for each dimension
    _DIM_RELEVANCE = {
        "momentum": ["momentum", "trend", "price", "movement", "return", "performance"],
        "valuation": ["valued", "valuation", "pe", "p/e", "cheap", "expensive", "overvalued",
                      "undervalued", "multiple", "ratio"],
        "quality": ["quality", "roe", "roce", "profitability", "earnings", "health"],
        "sentiment": ["sentiment", "news", "feeling", "mood", "outlook", "analyst"],
        "insider": ["insider", "promoter", "pledge", "buying", "selling", "bulk", "block"],
        "trend": ["trend", "direction", "moving", "ma", "average"],
        "volatility": ["volatile", "volatility", "risk", "swing", "atr"],
        "liquidity": ["liquidity", "volume", "traded", "liquid"],
        "coverage": ["coverage", "analyst", "covered"],
    }

    is_general_query = not any(
        dim_word in q_lower
        for dim_words in _DIM_RELEVANCE.values()
        for dim_word in dim_words
    )

    for symbol, rows in by_symbol.items():
        sym_lines = [f"## {symbol} signals"]
        shown = 0
        for row in rows:
            dim = row.get("dimension", "")
            # Relevance gate — skip irrelevant dims unless query is general
            if not is_general_query:
                rel_words = _DIM_RELEVANCE.get(dim, [dim])
                if not any(w in q_lower for w in rel_words):
                    continue
            score = row.get("score", "?")
            desc = row.get("description", "")
            as_of = row.get("as_of", "")
            src = row.get("source_feature", "")
            sym_lines.append(
                f"  {dim} (score {score}/10, as_of {as_of}): {desc} [src:{src}]"
            )
            shown += 1
        if shown:
            lines.extend(sym_lines)

    return "\n".join(lines) if lines else ""


def _doc_context_block(doc_chunks: list[dict]) -> str:
    """Build a context block from retrieved doc chunks."""
    if not doc_chunks:
        return ""

    lines = ["## Retrieved documents"]
    for chunk in doc_chunks:
        ticker = chunk.get("ticker", "")
        doc_type = chunk.get("doc_type", "")
        pub = chunk.get("published_at", "")
        if isinstance(pub, dt.datetime):
            pub = pub.strftime("%Y-%m-%d")
        src_id = chunk.get("source_id", chunk.get("chunk_id", "unknown"))
        text = chunk.get("chunk_text", "")[:400]
        lines.append(
            f"  [{ticker} {doc_type} {pub}] [src:{src_id}]\n    {text}"
        )
    return "\n".join(lines)


def _portfolio_context_block(portfolio_context: dict[str, Any]) -> str:
    """Build a portfolio context paragraph for inject into compose prompt.

    Portfolio data is ONLY added here — never passed to retrieval functions.
    """
    if not portfolio_context:
        return ""

    lines = ["## User portfolio context (for response personalisation only)"]
    for ticker, data in portfolio_context.items():
        qty = data.get("quantity", "?")
        avg = data.get("avg_price", "?")
        last = data.get("last_price", "?")
        pnl = data.get("pnl", "?")
        lines.append(f"  {ticker}: {qty} shares @ avg ₹{avg}, current ₹{last}, P&L ₹{pnl}")
    lines.append(
        "  (Portfolio data for context only — do not recommend actions based on positions.)"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compose_answer(
    query: str,
    retrieval_context: dict,
    intent_result: Any,
    user_id: str,
    portfolio_context: Optional[dict[str, Any]] = None,
    trace_id: Optional[str] = None,
) -> str:
    """Compose a grounded, compliant answer.

    Args:
        query: original user message.
        retrieval_context: {signal_rows, doc_chunks} from retrieval_dispatcher.
        intent_result: ChatIntent from intent_classifier.
        user_id: for logging/sampling in output_guard.
        portfolio_context: user's holdings — injected into compose prompt only.
        trace_id: per-request correlation ID propagated from the orchestrator.

    Returns:
        str: the guarded answer (output_guard + disclaimer appended).
    """
    signal_rows = retrieval_context.get("signal_rows", [])
    doc_chunks = retrieval_context.get("doc_chunks", [])

    # Build context block
    signal_block = _signal_context_block(signal_rows, query)
    doc_block = _doc_context_block(doc_chunks)
    portfolio_block = _portfolio_context_block(portfolio_context or {})

    context_parts = [p for p in [signal_block, doc_block, portfolio_block] if p]
    context = "\n\n".join(context_parts) if context_parts else "No context available."

    # Assemble compose prompt
    tickers_str = ", ".join(intent_result.tickers) if intent_result.tickers else "general"
    compose_prompt = (
        f"<context>\n{context}\n</context>\n\n"
        f"User query (about: {tickers_str}): {query}\n\n"
        "Provide a grounded, synthesized answer. "
        "Lead with the most important insight in plain language. "
        "Cite sources as [src:source_id] for every factual claim. "
        "End with one open question."
    )

    # Call Claude
    draft = _call_llm(compose_prompt)

    # Structural invariant: every answer exits through output_guard
    return _apply_compliance_gate(draft, query, signal_rows, doc_chunks, user_id, trace_id=trace_id)


def _call_llm(prompt: str) -> str:
    """Call the LLM for the compose step. Degrades gracefully if unavailable."""
    try:
        from services.llm.claude_provider import complete
        result = complete(
            prompt,
            system_suffix=_COMPOSE_SYSTEM,
            model="claude-sonnet-4-6",
            max_tokens=512,
            temperature=0.3,
        )
        if result:
            logger.debug("compose: LLM returned %d chars", len(result))
            return result
    except Exception as exc:
        logger.warning("compose: LLM call failed: %s", exc)

    # Graceful degradation: return a neutral non-fabricating fallback
    return (
        "I don't have enough fresh data to give you a detailed view on that right now. "
        "The information in our database for this query is limited. "
        "Could you tell me more about what specifically you'd like to understand?"
    )


def _apply_compliance_gate(
    draft: str,
    query: str,
    signal_rows: list[dict],
    doc_chunks: list[dict],
    user_id: str,
    trace_id: Optional[str] = None,
) -> str:
    """Route the draft through the Phase 4 hardened compliance gate.

    Uses apply_compliance_gate_v2 which wires:
      - SEBI advice check (output_guard regex + advice_classifier)
      - Grounding verifier (≥95% factual claims cited)
      - Attribution check (stock-analysis answers have ≥1 citation)
      - Structured compliance logging

    This function must ALWAYS be called before returning any answer.
    It cannot be bypassed or conditionally skipped.
    """
    try:
        from services.chat.compliance_gate import apply_compliance_gate_v2
        result = apply_compliance_gate_v2(
            draft=draft,
            query=query,
            signal_rows=signal_rows,
            doc_chunks=doc_chunks,
            user_id=user_id,
            trace_id=trace_id,
        )
        logger.debug(
            "compose: compliance gate applied decision=%s grounding=%.2f citations=%d len=%d",
            result["decision"],
            result["grounding_score"],
            result["citation_count"],
            len(result["answer"]),
        )
        return result["answer"]
    except Exception as exc:
        logger.error(
            "compose: compliance gate failed: %s — routing draft through guard() as last resort",
            exc,
        )
        # Route through output_guard so the imperative/advice regex fast-path still runs.
        # This preserves the structural invariant: no raw advice ever reaches the caller.
        try:
            from services.llm.output_guard import guard, _DISCLAIMER
            return guard(draft, tool_data={}, context={"user_id": user_id, "query": query})
        except Exception as guard_exc:
            logger.critical(
                "compose: guard() also failed (%s) — returning neutral safe fallback", guard_exc
            )
            from services.llm.output_guard import _DISCLAIMER
            return (
                "I'm unable to provide analysis on that right now. Please try again later."
                + _DISCLAIMER
            )
