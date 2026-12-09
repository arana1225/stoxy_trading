"""Phase 7 — Deep Research graph (Wave 2, async, Pro+).

LangGraph plan → parallel-retrieve → synthesize → critique → compose.
MemorySaver by default; PostgresSaver available for production (pass as checkpointer arg).

Same compliance gate as the fast path — structural invariant is never violated:
  (1) Every answer exits through apply_compliance_gate_v2.
  (2) Portfolio data (portfolio_context) is never passed to retrieval — compose only.

Nodes:
  plan            — decompose query into 2-3 sub-questions (Haiku/Flash)
  parallel_retrieve — dispatch_retrieval per sub-question, merge results
  synthesize      — combine retrieved context into a structured synthesis (Claude)
  critique        — devil's advocate: flag factual errors, sourcing gaps (Claude)
  compose         — final polish + compliance gate

Public API
----------
    build_deep_research_graph(checkpointer=None) -> CompiledGraph
    run_deep_research(query, user_id, tier, thread_id, checkpointer, portfolio_context) -> dict
    DeepResearchTierError
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import time
import uuid
from typing import Any, Optional

logger = logging.getLogger("stoxy.chat.deep_research")

try:
    from services.db.session import DATABASE_URL
except Exception:
    DATABASE_URL = "sqlite:///"  # safe default for environments without the DB module

# ---------------------------------------------------------------------------
# Tier gate
# ---------------------------------------------------------------------------

_PRO_PLUS_TIERS = {"pro_plus", "pro+"}


class DeepResearchTierError(PermissionError):
    """Raised when a user below Pro+ attempts deep research."""


# ---------------------------------------------------------------------------
# LangGraph state
# ---------------------------------------------------------------------------

from typing import TypedDict


class DeepResearchState(TypedDict, total=False):
    # Inputs
    query: str
    user_id: str
    tickers: list
    tier: str
    portfolio_context: dict   # compose-only; never passed to retrieval

    # Plan output
    sub_questions: list       # list of str

    # Parallel-retrieve output
    retrieved_contexts: list  # list of retrieval dicts (one per sub-question)

    # Synthesize output
    synthesis: str

    # Critique output
    critique_notes: str

    # Compose output
    final_answer: str
    compliance_result: dict

    # Bookkeeping
    step_completed: int       # incremented at every node (0→5 by compose)
    cost_estimate: float      # rough USD estimate, tracked across nodes


# ---------------------------------------------------------------------------
# Module-level patchable LLM + retrieval references
# These are called by nodes; tests patch them at this namespace.
# ---------------------------------------------------------------------------

def _llm_complete(prompt: str, **kwargs) -> str:
    """Plan LLM call — cheap model (Haiku / Flash). Wrapped by guard() per INV-LLM-008."""
    try:
        from services.llm.claude_provider import get_provider
        from services.llm.output_guard import guard
        provider = get_provider()
        if provider is None:
            return "1. What are the key financials?\n2. What is the market context?"
        raw = guard(provider.complete(prompt, max_tokens=256), tool_data={})
        return raw
    except Exception as exc:
        logger.warning("deep_research._llm_complete: %s", exc)
        return "1. Key financials?\n2. Market context?"


def _llm_complete_synthesis(synthesis_prompt: str, **kwargs) -> str:
    """Synthesis LLM call — main Claude model. Wrapped by guard() per INV-LLM-008."""
    try:
        from services.llm.claude_provider import get_provider
        from services.llm.output_guard import guard
        provider = get_provider()
        if provider is None:
            return "Synthesis unavailable — provider not configured."
        raw = guard(provider.complete(synthesis_prompt, max_tokens=1024), tool_data={})
        return raw
    except Exception as exc:
        logger.warning("deep_research._llm_complete_synthesis: %s", exc)
        return "Synthesis unavailable."


def _llm_complete_critique(critique_prompt: str, **kwargs) -> str:
    """Critique LLM call — devil's advocate pass. Wrapped by guard() per INV-LLM-008."""
    try:
        from services.llm.claude_provider import get_provider
        from services.llm.output_guard import guard
        provider = get_provider()
        if provider is None:
            return "No major errors detected (provider not configured)."
        raw = guard(provider.complete(critique_prompt, max_tokens=512), tool_data={})
        return raw
    except Exception as exc:
        logger.warning("deep_research._llm_complete_critique: %s", exc)
        return "Critique unavailable."


def _llm_complete_compose(compose_prompt: str, **kwargs) -> str:
    """Final compose LLM call — main Claude model. Wrapped by guard() per INV-LLM-008."""
    try:
        from services.llm.claude_provider import get_provider
        from services.llm.output_guard import guard
        provider = get_provider()
        if provider is None:
            return "Answer unavailable — provider not configured."
        raw = guard(provider.complete(compose_prompt, max_tokens=1024), tool_data={})
        return raw
    except Exception as exc:
        logger.warning("deep_research._llm_complete_compose: %s", exc)
        return "Answer unavailable."


def _dispatch_retrieval(tickers: list, query: str, freshness: str = "ANALYTICAL") -> dict:
    """Run the retrieval dispatcher (signal store + doc store)."""
    try:
        import asyncio
        from services.chat.retrieval_dispatcher import dispatch_retrieval

        try:
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(
                dispatch_retrieval(tickers=tickers, query=query, freshness=freshness)
            )
        except RuntimeError:
            loop = asyncio.new_event_loop()
            try:
                return loop.run_until_complete(
                    dispatch_retrieval(tickers=tickers, query=query, freshness=freshness)
                )
            finally:
                loop.close()
    except Exception as exc:
        logger.warning("deep_research._dispatch_retrieval: %s", exc)
        return {"signal_rows": [], "doc_chunks": [], "latency_ms": 0}


def _apply_compliance(
    draft: str,
    query: str,
    signal_rows: list,
    doc_chunks: list,
    user_id: str,
    tickers: Optional[list] = None,
) -> dict:
    """Apply the Phase 4 compliance gate."""
    from services.chat.compliance_gate import apply_compliance_gate_v2

    return apply_compliance_gate_v2(
        draft=draft,
        query=query,
        signal_rows=signal_rows,
        doc_chunks=doc_chunks,
        user_id=user_id,
        tickers=tickers,
    )


# ---------------------------------------------------------------------------
# Node implementations
# ---------------------------------------------------------------------------

_PLAN_PROMPT_TMPL = """\
You are a senior financial research analyst decomposing a user question into a tight \
research plan for an Indian equity context.

User query: {query}
Relevant tickers: {tickers}

Produce 2-3 focused sub-questions that, together, fully answer the query. \
Each sub-question should map to a distinct information need (e.g., recent results, \
market context, analyst consensus). Number them 1. 2. 3.

Sub-questions:"""


def _plan_node(state: DeepResearchState) -> dict:
    query = state["query"]
    tickers = state.get("tickers", [])

    prompt = _PLAN_PROMPT_TMPL.format(query=query, tickers=", ".join(tickers) or "general")
    response = _llm_complete(prompt)

    # Parse numbered lines into sub-questions
    sub_questions: list[str] = []
    for line in response.strip().splitlines():
        line = line.strip()
        if line and (line[0].isdigit() or line.startswith("-")):
            # Strip leading "1. " or "- "
            text = line.lstrip("0123456789.-) ").strip()
            if text:
                sub_questions.append(text)

    if not sub_questions:
        sub_questions = [query]  # fallback: use original query as single question

    logger.debug("deep_research plan: %d sub-questions for query=%r", len(sub_questions), query[:60])

    return {
        "sub_questions": sub_questions,
        "step_completed": 1,
        "cost_estimate": 0.0002,  # rough: ~1k tokens @ Haiku pricing
    }


def _parallel_retrieve_node(state: DeepResearchState) -> dict:
    """Dispatch retrieval for each sub-question concurrently, then merge results.

    Uses ThreadPoolExecutor so sub-question fetches run in parallel rather than
    sequentially. Results are sorted back into sub_questions order for determinism.
    """
    sub_questions = state.get("sub_questions", [state.get("query", "")])
    tickers = state.get("tickers", [])

    def _fetch_one(sq: str) -> dict:
        ctx = _dispatch_retrieval(tickers=tickers, query=sq, freshness="ANALYTICAL")
        return {"sub_question": sq, "context": ctx}

    n = len(sub_questions)
    with concurrent.futures.ThreadPoolExecutor(max_workers=n or 1) as executor:
        future_to_idx = {
            executor.submit(_fetch_one, sq): i
            for i, sq in enumerate(sub_questions)
        }
        indexed_results: list[tuple[int, dict]] = []
        for future in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[future]
            indexed_results.append((idx, future.result()))

    # Restore original order
    indexed_results.sort(key=lambda x: x[0])
    retrieved_contexts = [r for _, r in indexed_results]

    all_signal_rows: list[dict] = []
    all_doc_chunks: list[dict] = []
    for item in retrieved_contexts:
        ctx = item["context"]
        all_signal_rows.extend(ctx.get("signal_rows", []))
        all_doc_chunks.extend(ctx.get("doc_chunks", []))

    # Deduplicate doc chunks by chunk_id
    seen_ids: set[str] = set()
    deduped_chunks: list[dict] = []
    for c in all_doc_chunks:
        cid = c.get("chunk_id", c.get("source_id", str(id(c))))
        if cid not in seen_ids:
            seen_ids.add(cid)
            deduped_chunks.append(c)

    logger.debug(
        "deep_research retrieve: %d sub-questions (parallel) → %d signal rows, %d doc chunks",
        len(sub_questions), len(all_signal_rows), len(deduped_chunks),
    )

    return {
        "retrieved_contexts": retrieved_contexts,
        "_merged_signal_rows": all_signal_rows,
        "_merged_doc_chunks": deduped_chunks,
        "step_completed": 2,
        "cost_estimate": state.get("cost_estimate", 0.0) + 0.0,
    }


_SYNTHESIS_PROMPT_TMPL = """\
You are synthesizing a research report for an Indian equity investor.

Original query: {query}

Retrieved context:
{context_block}

Write a clear, structured synthesis that addresses the query. Use [src:CHUNK_ID] \
to cite sources. Lead with the most important insight. Do not give buy/sell advice. \
Synthesize conflicts rather than listing them. Under 300 words.

Synthesis:"""


def _synthesize_node(state: DeepResearchState) -> dict:
    query = state.get("query", "")
    retrieved_contexts = state.get("retrieved_contexts", [])

    # Build context block from all retrieved chunks
    lines: list[str] = []
    for ctx_item in retrieved_contexts:
        sq = ctx_item.get("sub_question", "")
        ctx = ctx_item.get("context", {})
        if sq:
            lines.append(f"[Sub-question: {sq}]")
        for chunk in ctx.get("doc_chunks", [])[:3]:
            cid = chunk.get("chunk_id", "")
            text = chunk.get("chunk_text", "")[:200]
            lines.append(f"  [src:{cid}] {text}")
        for row in ctx.get("signal_rows", [])[:2]:
            dim = row.get("dimension", "")
            score = row.get("score", "")
            horizon = row.get("horizon", "")
            ticker = row.get("symbol", "")
            lines.append(f"  Signal: {ticker} {dim} ({horizon}) = {score}/10")

    context_block = "\n".join(lines) if lines else "(no retrieved context)"
    prompt = _SYNTHESIS_PROMPT_TMPL.format(query=query, context_block=context_block)
    synthesis = _llm_complete_synthesis(prompt)

    return {
        "synthesis": synthesis,
        "step_completed": 3,
        "cost_estimate": state.get("cost_estimate", 0.0) + 0.002,
    }


_CRITIQUE_PROMPT_TMPL = """\
You are a critical reviewer for an Indian equity research report. Your job is to \
identify factual errors, unsupported claims, or misleading statements.

Retrieved sources (ground truth):
{context_block}

Draft synthesis to critique:
{synthesis}

For each problem you find, prefix the line with ERROR_N: where N is the error number. \
If no significant errors, state "No major errors detected."

Critique:"""


def _critique_node(state: DeepResearchState) -> dict:
    synthesis = state.get("synthesis", "")
    retrieved_contexts = state.get("retrieved_contexts", [])

    # Rebuild context block for critique
    lines: list[str] = []
    for ctx_item in retrieved_contexts:
        ctx = ctx_item.get("context", {})
        for chunk in ctx.get("doc_chunks", [])[:3]:
            cid = chunk.get("chunk_id", "")
            text = chunk.get("chunk_text", "")[:200]
            lines.append(f"[src:{cid}] {text}")

    context_block = "\n".join(lines) if lines else "(no sources)"
    prompt = _CRITIQUE_PROMPT_TMPL.format(context_block=context_block, synthesis=synthesis)
    critique_notes = _llm_complete_critique(prompt)

    return {
        "critique_notes": critique_notes,
        "step_completed": 4,
        "cost_estimate": state.get("cost_estimate", 0.0) + 0.001,
    }


_COMPOSE_PROMPT_TMPL = """\
You are writing the final answer for an Indian equity investor.

Original query: {query}
Synthesis: {synthesis}
Critique notes: {critique_notes}
Portfolio context: {portfolio_note}

Incorporate the critique. Fix any identified errors. Keep citations [src:X]. \
Do NOT give buy/sell recommendations. Under 250 words.

Final answer:"""


def _compose_node(state: DeepResearchState) -> dict:
    query = state.get("query", "")
    synthesis = state.get("synthesis", "")
    critique_notes = state.get("critique_notes", "")
    user_id = state.get("user_id", "anonymous")
    tickers = state.get("tickers", [])
    portfolio_context = state.get("portfolio_context")
    retrieved_contexts = state.get("retrieved_contexts", [])

    # Portfolio note for compose only — never passes to retrieval
    portfolio_note = "(no portfolio context)" if not portfolio_context else (
        f"User holds: {', '.join(h.get('symbol','?') for h in portfolio_context.get('holdings', []))}"
        " — personalize framing but do not cite holdings as retrieved data."
    )

    prompt = _COMPOSE_PROMPT_TMPL.format(
        query=query,
        synthesis=synthesis,
        critique_notes=critique_notes,
        portfolio_note=portfolio_note,
    )
    draft = _llm_complete_compose(prompt)

    # Collect merged signal rows and doc chunks for compliance gate
    all_signal_rows: list[dict] = []
    all_doc_chunks: list[dict] = []
    for ctx_item in retrieved_contexts:
        ctx = ctx_item.get("context", {})
        all_signal_rows.extend(ctx.get("signal_rows", []))
        all_doc_chunks.extend(ctx.get("doc_chunks", []))

    compliance_result = _apply_compliance(
        draft=draft,
        query=query,
        signal_rows=all_signal_rows,
        doc_chunks=all_doc_chunks,
        user_id=user_id,
        tickers=tickers or None,
    )

    return {
        "final_answer": compliance_result["answer"],
        "compliance_result": compliance_result,
        "step_completed": 5,
        "cost_estimate": state.get("cost_estimate", 0.0) + 0.002,
    }


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

def get_postgres_checkpointer():
    """Create a PostgresSaver checkpointer for production use.

    Required for production deployments where graph state must survive restarts
    and be resumable across workers. Call once at app startup and pass the result
    to build_deep_research_graph(checkpointer=...).

    Returns:
        PostgresSaver if on Postgres, otherwise None (caller falls back to MemorySaver).
    """
    if not DATABASE_URL.startswith("postgresql"):
        logger.info("get_postgres_checkpointer: not on Postgres — returning None")
        return None
    try:
        from langgraph.checkpoint.postgres import PostgresSaver  # type: ignore[import]
        checkpointer = PostgresSaver.from_conn_string(DATABASE_URL)
        checkpointer.setup()  # creates checkpoint tables if they don't exist
        logger.info("get_postgres_checkpointer: PostgresSaver ready at %s", DATABASE_URL[:30])
        return checkpointer
    except Exception as exc:
        logger.warning(
            "get_postgres_checkpointer: failed (%s) — fall back to MemorySaver", exc
        )
        return None


def build_deep_research_graph(checkpointer=None):
    """Build and compile the deep-research LangGraph graph.

    Args:
        checkpointer: LangGraph checkpointer (MemorySaver, PostgresSaver, …).
                      When None, a fresh MemorySaver is used. For production,
                      pass get_postgres_checkpointer() so state survives restarts.

    Returns:
        Compiled LangGraph graph.
    """
    from langgraph.graph import StateGraph, START, END

    if checkpointer is None:
        from langgraph.checkpoint.memory import MemorySaver
        checkpointer = MemorySaver()

    builder = StateGraph(DeepResearchState)
    builder.add_node("plan", _plan_node)
    builder.add_node("parallel_retrieve", _parallel_retrieve_node)
    builder.add_node("synthesize", _synthesize_node)
    builder.add_node("critique", _critique_node)
    builder.add_node("compose", _compose_node)

    builder.add_edge(START, "plan")
    builder.add_edge("plan", "parallel_retrieve")
    builder.add_edge("parallel_retrieve", "synthesize")
    builder.add_edge("synthesize", "critique")
    builder.add_edge("critique", "compose")
    builder.add_edge("compose", END)

    return builder.compile(checkpointer=checkpointer)


# ---------------------------------------------------------------------------
# Public convenience API
# ---------------------------------------------------------------------------

_PRO_PLUS_REQUIRED_MSG = (
    "Deep Research is available on the Pro+ plan only. "
    "Upgrade at stoxy.in/upgrade to access multi-step research."
)


def run_deep_research(
    query: str,
    user_id: str,
    tier: str,
    tickers: Optional[list] = None,
    portfolio_context: Optional[dict] = None,
    thread_id: Optional[str] = None,
    checkpointer=None,
) -> dict:
    """Run the deep-research graph synchronously.

    Tier gate: Pro+ only. Raises DeepResearchTierError for free/pro users.

    Args:
        query:             User's research question.
        user_id:           Caller's user ID (for compliance logging, budget).
        tier:              User's subscription tier ("free" | "pro" | "pro_plus").
        tickers:           NSE symbols extracted from the query (optional).
        portfolio_context: Holdings dict — compose-only (never passed to retrieval).
        thread_id:         LangGraph thread ID for checkpointing (generated if None).
        checkpointer:      LangGraph checkpointer. Defaults to MemorySaver.

    Returns:
        Final state dict with keys:
            sub_questions, retrieved_contexts, synthesis, critique_notes,
            final_answer, compliance_result, step_completed, cost_estimate.
    """
    if tier.lower().replace("-", "_") not in _PRO_PLUS_TIERS:
        raise DeepResearchTierError(_PRO_PLUS_REQUIRED_MSG)

    graph = build_deep_research_graph(checkpointer=checkpointer)
    tid = thread_id or str(uuid.uuid4())

    initial_state: DeepResearchState = {
        "query": query,
        "user_id": user_id,
        "tickers": tickers or [],
        "tier": tier,
        "step_completed": 0,
        "cost_estimate": 0.0,
    }
    if portfolio_context is not None:
        initial_state["portfolio_context"] = portfolio_context

    config = {"configurable": {"thread_id": tid}}
    result = graph.invoke(initial_state, config=config)

    logger.info(
        "deep_research DONE user=%s tier=%s steps=%d cost=%.4f answer_len=%d",
        user_id, tier,
        result.get("step_completed", 0),
        result.get("cost_estimate", 0),
        len(result.get("final_answer", "")),
    )
    return result
