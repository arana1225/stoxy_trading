"""Phase 3 — Retrieval Dispatcher.

Runs signal-store and doc-store retrieval in parallel for the fast path.

Two invariants enforced here (never violate):
  1. Portfolio data never enters any retrieval/fetch query.
     `portfolio_context` is accepted as a parameter but is NEVER forwarded
     to the signal store query or the doc retriever.  Personalization happens
     in the compose layer after retrieval completes.
  2. Ticker-bleed = 0: the doc retriever enforces this internally (§7.2).

Public API
----------
    dispatch_retrieval(tickers, query, freshness, portfolio_context=None) -> dict
        Returns:
            {
              "signal_rows": list[dict],   # from signal_scores table
              "doc_chunks": list[dict],    # from doc_chunks table (RetrievedChunk → dict)
              "latency_ms": float,
            }
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from typing import Any, Optional

logger = logging.getLogger("stoxy.chat.retrieval_dispatcher")

_DEFAULT_K_DOCS = 5
_DEFAULT_MAX_AGE_DAYS = 90
_DEFAULT_SIGNAL_HORIZONS = ("1d", "5d", "21d", "63d")
_DEFAULT_SIGNAL_DIMS = ("momentum", "valuation", "quality", "sentiment", "insider",
                        "trend", "volatility", "liquidity", "coverage")


# ---------------------------------------------------------------------------
# Signal store reader (sync, wraps SQLAlchemy ORM)
# ---------------------------------------------------------------------------

def _read_signal_rows(tickers: list[str]) -> list[dict]:
    """Read the latest signal_scores rows for the given tickers.

    Returns rows for all core + technical dimensions across all horizons,
    ordered by (symbol, dimension, horizon).  Empty list if no signals.
    """
    if not tickers:
        return []

    try:
        from services.db.session import SessionLocal
        from services.db.models import SignalScore
        from sqlalchemy import func

        db = SessionLocal()
        try:
            upper = [t.upper() for t in tickers]
            # Latest as_of per (symbol, dimension, horizon)
            sub = (
                db.query(
                    SignalScore.symbol,
                    SignalScore.dimension,
                    SignalScore.horizon,
                    func.max(SignalScore.as_of).label("max_as_of"),
                )
                .filter(SignalScore.symbol.in_(upper))
                .group_by(SignalScore.symbol, SignalScore.dimension, SignalScore.horizon)
                .subquery()
            )
            rows = (
                db.query(SignalScore)
                .join(
                    sub,
                    (SignalScore.symbol == sub.c.symbol)
                    & (SignalScore.dimension == sub.c.dimension)
                    & (SignalScore.horizon == sub.c.horizon)
                    & (SignalScore.as_of == sub.c.max_as_of),
                )
                .all()
            )
            result = [
                {
                    "symbol": r.symbol,
                    "as_of": r.as_of,
                    "dimension": r.dimension,
                    "horizon": r.horizon,
                    "dimension_class": r.dimension_class,
                    "score": r.score,
                    "label": r.label,
                    "description": r.description,
                    "source_feature": r.source_feature,
                    "source_url": r.source_url,
                    "computed_method": r.computed_method,
                    "computed_at": r.computed_at,
                }
                for r in rows
            ]
            logger.debug(
                "signal_store read: tickers=%s rows=%d",
                tickers, len(result),
            )
            return result
        finally:
            db.close()
    except Exception as exc:
        logger.warning("signal_store read failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Doc store reader (sync, wraps retrieve_docs)
# ---------------------------------------------------------------------------

def _read_doc_chunks(tickers: list[str], query: str, k: int = _DEFAULT_K_DOCS) -> list[dict]:
    """Retrieve doc chunks for the given tickers using the hybrid retriever."""
    try:
        from services.retrieval.doc_retriever import retrieve_docs

        chunks = retrieve_docs(
            query=query,
            tickers=tickers if tickers else [],
            max_age_days=_DEFAULT_MAX_AGE_DAYS,
            k=k,
        )
        result = [
            {
                "chunk_id": c.chunk_id,
                "doc_id": c.doc_id,
                "ticker": c.ticker,
                "doc_type": c.doc_type,
                "source_id": c.source_id,
                "source_url": c.source_url,
                "published_at": c.published_at,
                "chunk_text": c.chunk_text,
                "title": c.title,
                "score": c.score,
                "retrieval_method": c.retrieval_method,
            }
            for c in chunks
        ]
        logger.debug(
            "doc_store read: tickers=%s chunks=%d",
            tickers, len(result),
        )
        return result
    except Exception as exc:
        logger.warning("doc_store read failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Async wrappers for concurrent execution
# ---------------------------------------------------------------------------

async def _async_read_signals(tickers: list[str]) -> list[dict]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _read_signal_rows, tickers)


async def _async_read_docs(tickers: list[str], query: str) -> list[dict]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _read_doc_chunks, tickers, query)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def dispatch_retrieval(
    tickers: list[str],
    query: str,
    freshness: str,
    portfolio_context: Optional[dict[str, Any]] = None,
    k_docs: int = _DEFAULT_K_DOCS,
    trace_id: Optional[str] = None,
) -> dict:
    """Run signal-store and doc-store retrieval in parallel.

    INVARIANT: portfolio_context is accepted here but NEVER forwarded to
    signal or doc retrieval queries. Portfolio data stays in the compose layer.

    Args:
        tickers: NSE symbols to retrieve for. Empty = cross-sectional.
        query: natural-language query string (used for doc vector search).
        freshness: "FRESH" | "ANALYTICAL" (currently informational; will gate
                   live-fetch in Phase 6).
        portfolio_context: user's holdings dict — silently ignored here.
        k_docs: max doc chunks to retrieve.
        trace_id: per-request correlation ID propagated from the orchestrator.

    Returns:
        {signal_rows, doc_chunks, latency_ms, trace_id}
    """
    # portfolio_context is intentionally not used — it must never enter retrieval
    if portfolio_context:
        logger.debug(
            "dispatch_retrieval: portfolio_context present for %d symbols — "
            "NOT forwarded to retrieval (compose-layer only, §invariant)",
            len(portfolio_context),
        )

    t0 = time.perf_counter()

    # Run signal + doc retrieval concurrently
    signal_task = asyncio.create_task(_async_read_signals(tickers))
    doc_task = asyncio.create_task(_async_read_docs(tickers, query))
    signal_rows, doc_chunks = await asyncio.gather(signal_task, doc_task)

    latency_ms = (time.perf_counter() - t0) * 1000

    logger.debug(
        "dispatch_retrieval: trace_id=%s tickers=%s freshness=%s signal_rows=%d doc_chunks=%d latency=%.1fms",
        trace_id, tickers, freshness, len(signal_rows), len(doc_chunks), latency_ms,
    )

    return {
        "signal_rows": signal_rows,
        "doc_chunks": doc_chunks,
        "latency_ms": round(latency_ms, 1),
        "trace_id": trace_id,
    }
