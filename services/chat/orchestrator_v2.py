"""Phase 6 — Chat Orchestrator v2 (fast path + fresh path active).

Thin roll-your-own orchestrator (§3.5):
  intent classifier → freshness router → parallel async retrieval →
  Claude compose → compliance gate

Phase 3: live-fetch branch was STUBBED.
Phase 5: portfolio overlay added (fast_path_chat_with_portfolio).
Phase 6: live-fetch ACTIVATED via freshness_router + LiveFetchArm.
         The LiveFetchStub is no longer used on FRESH or abnormal-state queries.

Two structural invariants (never violate):
  1. Every answer exits through the compliance gate (composer enforces).
  2. Portfolio data (portfolio_context) is passed ONLY to compose_answer —
     never to dispatch_retrieval, live_fetch, or any retrieval-path function.

Public API
----------
    fast_path_chat(user_msg, user_id, portfolio_context=None) -> str
    fast_path_chat_with_portfolio(user_msg, user_id, broker_connected) -> str
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Optional

logger = logging.getLogger("stoxy.chat.orchestrator_v2")

# ---------------------------------------------------------------------------
# Module-level imports (patchable by tests via services.chat.orchestrator_v2.*)
# ---------------------------------------------------------------------------

# Phase 5 — portfolio overlay
try:
    from services.chat.portfolio_pulse import get_portfolio_pulse, pulse_to_compose_context
except ImportError:
    get_portfolio_pulse = None  # type: ignore[assignment]
    pulse_to_compose_context = None  # type: ignore[assignment]

# Phase 3 — core pipeline
try:
    from services.chat.composer import compose_answer
    from services.chat.intent_classifier import classify_chat_intent
    from services.chat.retrieval_dispatcher import dispatch_retrieval
except ImportError:
    compose_answer = None  # type: ignore[assignment]
    classify_chat_intent = None  # type: ignore[assignment]
    dispatch_retrieval = None  # type: ignore[assignment]

# Phase 6 — freshness router + live-fetch arm (patchable)
try:
    from services.chat.freshness_router import route_for_freshness
    from services.chat.live_fetch import LiveFetchArm
except ImportError:
    route_for_freshness = None  # type: ignore[assignment]
    LiveFetchArm = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Fast-path chat (Phase 3 + Phase 6)
# ---------------------------------------------------------------------------

def fast_path_chat(
    user_msg: str,
    user_id: str,
    portfolio_context: Optional[dict[str, Any]] = None,
) -> str:
    """Run the fast-path (and, in Phase 6, fresh-path) chat pipeline.

    Stages:
      1. Classify intent (FRESH vs ANALYTICAL × scope)
      2. Freshness routing (Phase 6) — LIVE_FETCH or FAST
      3. Live-fetch arm (Phase 6) — only when routing_decision == LIVE_FETCH
      4. Dispatch parallel retrieval (signal store + doc store)
      5. Merge live-fetch results into retrieval context as doc chunks
      6. Compose answer with Claude (compliance gate applied inside composer)

    Args:
        user_msg:          Raw user input.
        user_id:           Caller's user ID (for logging, budget, sampling).
        portfolio_context: User's holdings dict — passed to composer only
                           (Structural invariant 2).

    Returns:
        Guarded, compliant answer string.
    """
    t0 = time.perf_counter()
    trace_id = str(uuid.uuid4())

    # Use module-level references so tests can patch via this module's namespace
    import services.chat.orchestrator_v2 as _self

    # ── Stage 1: intent classification ──────────────────────────────────────
    _classify = _self.classify_chat_intent or __import__(
        "services.chat.intent_classifier", fromlist=["classify_chat_intent"]
    ).classify_chat_intent
    intent = _classify(user_msg)

    logger.debug(
        "orchestrator_v2: trace_id=%s user=%s freshness=%s scope=%s tickers=%s",
        trace_id, user_id, intent.freshness, intent.scope, intent.tickers,
    )

    # ── Stage 2 + 3: freshness routing + live-fetch arm ─────────────────────
    live_fetch_results: dict = {}

    _route = _self.route_for_freshness
    if _route is None:
        # Fallback: plain FRESH-check (Phase 3 behaviour) if router unavailable
        routing_decision = "LIVE_FETCH" if intent.freshness == "FRESH" else "FAST"
    else:
        routing_decision = _route(intent, tickers=intent.tickers)

    if routing_decision == "LIVE_FETCH":
        _FetchArm = _self.LiveFetchArm
        if _FetchArm is not None:
            arm = _FetchArm()
            live_fetch_results = arm.fetch(
                tickers=intent.tickers,
                query=user_msg,
                session_id=user_id,
                trace_id=trace_id,
            )
            logger.debug(
                "orchestrator_v2: LIVE_FETCH — live_hits=%d cache_hits=%d results=%d",
                live_fetch_results.get("live_hits", 0),
                live_fetch_results.get("cache_hits", 0),
                len(live_fetch_results.get("results", [])),
            )
        else:
            # Phase 6 arm not installed — fall through to fast path silently
            logger.warning("orchestrator_v2: LiveFetchArm unavailable; degrading to FAST path")
    else:
        logger.debug("orchestrator_v2: FAST path (routing_decision=%s)", routing_decision)

    # ── Stage 4: parallel async retrieval (signal + doc store) ───────────────
    # Portfolio context is NOT passed to retrieval (Structural invariant 2).
    _dispatch = _self.dispatch_retrieval or __import__(
        "services.chat.retrieval_dispatcher", fromlist=["dispatch_retrieval"]
    ).dispatch_retrieval
    try:
        retrieval_context = asyncio.get_event_loop().run_until_complete(
            _dispatch(
                tickers=intent.tickers,
                query=user_msg,
                freshness=intent.freshness,
                trace_id=trace_id,
            )
        )
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            retrieval_context = loop.run_until_complete(
                _dispatch(
                    tickers=intent.tickers,
                    query=user_msg,
                    freshness=intent.freshness,
                    trace_id=trace_id,
                )
            )
        finally:
            loop.close()

    logger.debug(
        "orchestrator_v2: retrieval done — signal_rows=%d doc_chunks=%d latency=%.1fms",
        len(retrieval_context.get("signal_rows", [])),
        len(retrieval_context.get("doc_chunks", [])),
        retrieval_context.get("latency_ms", 0),
    )

    # ── Stage 5: merge live-fetch results into retrieval context ─────────────
    live_results = live_fetch_results.get("results", [])
    if live_results:
        live_doc_chunks = [
            {
                "chunk_id": f"live_{r.get('source', 'nse')}_{i}",
                "doc_id": r.get("url", ""),
                "ticker": r.get("ticker", intent.tickers[0] if intent.tickers else ""),
                "doc_type": "announcement",
                "source_id": r.get("url", ""),
                "source_url": r.get("url", ""),
                "published_at": r.get("fetched_at", ""),
                "chunk_text": r.get("snippet", ""),
                "title": r.get("title", ""),
                "score": 0.95,
                "retrieval_method": "live_fetch",
            }
            for i, r in enumerate(live_results)
        ]
        # Live chunks prepended — they are the freshest, most relevant context
        retrieval_context = dict(retrieval_context)
        retrieval_context["doc_chunks"] = live_doc_chunks + retrieval_context.get("doc_chunks", [])
        retrieval_context["live_fetch_meta"] = {
            "cache_hits": live_fetch_results.get("cache_hits", 0),
            "live_hits": live_fetch_results.get("live_hits", 0),
            "result_count": len(live_results),
        }

    # ── Stage 6: compose + compliance gate ───────────────────────────────────
    _compose = _self.compose_answer or __import__(
        "services.chat.composer", fromlist=["compose_answer"]
    ).compose_answer
    answer = _compose(
        query=user_msg,
        retrieval_context=retrieval_context,
        intent_result=intent,
        user_id=user_id,
        portfolio_context=portfolio_context,
        trace_id=trace_id,
    )

    total_ms = (time.perf_counter() - t0) * 1000
    logger.debug(
        "orchestrator_v2: DONE trace_id=%s user=%s routing=%s total=%.1fms answer_len=%d",
        trace_id, user_id, routing_decision, total_ms, len(answer),
    )

    return answer


# ---------------------------------------------------------------------------
# Phase 5 — Portfolio overlay entry point (unchanged)
# ---------------------------------------------------------------------------

def fast_path_chat_with_portfolio(
    user_msg: str,
    user_id: str,
    broker_connected: bool = False,
) -> str:
    """Phase 5: fast_path_chat with automatic portfolio context injection.

    When broker_connected=True, reads the latest holdings snapshot and injects
    it into compose_answer as portfolio_context.  Portfolio data NEVER reaches
    dispatch_retrieval or live_fetch (Structural invariant 2).

    Args:
        user_msg:         Raw user message.
        user_id:          Caller's user ID.
        broker_connected: True if the user has an active broker account.

    Returns:
        Guarded, compliant answer string.
    """
    portfolio_context: Optional[dict[str, Any]] = None

    if broker_connected:
        try:
            pulse = get_portfolio_pulse(user_id)
            portfolio_context = pulse_to_compose_context(pulse) or None
            logger.debug(
                "orchestrator_v2: portfolio overlay — user=%s holdings=%d stale=%s",
                user_id, len(pulse.get("holdings", [])), pulse.get("stale"),
            )
        except Exception as exc:
            logger.warning(
                "orchestrator_v2: portfolio pulse failed user=%s: %s", user_id, exc
            )

    return fast_path_chat(user_msg, user_id, portfolio_context=portfolio_context)
