"""
Retrieval Fusion — P1.8.8
--------------------------
Combines raw FTS5 chunks from multiple Tier-2 sources into a ranked
top-K list using: source priority × recency decay × entity-match boost.

Formula per chunk:
    final_score = base_priority
                × e^(-Δh / τ)          (recency decay, τ=48h)
                × entity_boost          (1.5 if user holds ticker, 1.0 otherwise)
                × (-bm25_score / 10)    (BM25 is negative in SQLite; normalize)

Source priority weights:
    filings:    1.0   (official corporate disclosures — highest trust)
    news_items: 0.8   (curated RSS + safety-filtered)
    definitions:0.6   (evergreen reference — less time-sensitive)

Public API
----------
    fuse_results(chunks, user_tickers, top_k) -> list[dict]
    Each output chunk gains:
        _fused_score: float
        chunk_id:     str   (for citations)
"""

from __future__ import annotations

import math
import json
import logging
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger("stoxy.retrieval.fusion")

# Recency decay time constant — 48 hours
_TAU_HOURS = 48.0

_SOURCE_PRIORITY = {
    "filings": 1.0,
    "news_items": 0.8,
    "definitions": 0.6,
}

_ENTITY_BOOST = 1.5   # if user holds a ticker mentioned in the chunk
_DEFAULT_TOP_K = 6


def _hours_since(published_at: str) -> float:
    """Parse published_at ISO string and return hours since now."""
    if not published_at:
        return _TAU_HOURS  # unknown → treat as τ old
    try:
        # Handle both ISO and HTTP date formats gracefully
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(published_at[:19], fmt[:len(fmt)])
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                delta = datetime.now(timezone.utc) - dt
                return delta.total_seconds() / 3600.0
            except ValueError:
                continue
    except Exception:
        pass
    return _TAU_HOURS


def _tickers_in_chunk(chunk: dict) -> set[str]:
    """Extract ticker set from chunk's tickers field (JSON array string or list)."""
    raw = chunk.get("tickers", "[]")
    if isinstance(raw, list):
        return {t.upper() for t in raw}
    try:
        return {t.upper() for t in json.loads(raw)}
    except Exception:
        return set()


def _score_chunk(chunk: dict, user_tickers: set[str]) -> float:
    source = chunk.get("_source_table", "news_items")
    priority = _SOURCE_PRIORITY.get(source, 0.5)

    # Recency decay
    delta_h = _hours_since(chunk.get("published_at", ""))
    recency = math.exp(-delta_h / _TAU_HOURS)

    # Entity boost
    chunk_tickers = _tickers_in_chunk(chunk)
    boost = _ENTITY_BOOST if (chunk_tickers & user_tickers) else 1.0

    # BM25 is negative in SQLite; closer to 0 = better match. The Postgres/ORM
    # path has no bm25 and stores _score=None — treat that as the neutral default.
    raw = chunk.get("_score")
    bm25_raw = float(raw) if raw is not None else -10.0
    bm25_norm = max(0.0, (-bm25_raw) / 10.0)  # normalize to ~[0, 1]

    return priority * recency * boost * (1.0 + bm25_norm)


def fuse_results(
    chunks: list[dict],
    user_tickers: Optional[list[str]] = None,
    top_k: int = _DEFAULT_TOP_K,
) -> list[dict]:
    """
    Fuse and rank retrieval chunks.

    Args:
        chunks:       Raw chunk dicts from any Tier-2 search function.
                      Each must have: _source_table, published_at, _score, chunk_id.
        user_tickers: NSE symbols the user holds (for entity boost).
        top_k:        Max chunks to return (default 6).

    Returns:
        Top-K chunks sorted by _fused_score descending, each with _fused_score added.
    """
    user_ticker_set = {t.upper() for t in (user_tickers or [])}

    # Deduplicate by chunk_id
    seen: set[str] = set()
    unique: list[dict] = []
    for chunk in chunks:
        cid = chunk.get("chunk_id", "")
        if cid and cid not in seen:
            seen.add(cid)
            unique.append(chunk)
        elif not cid:
            unique.append(chunk)

    # Score and rank
    scored = []
    for chunk in unique:
        score = _score_chunk(chunk, user_ticker_set)
        scored.append({**chunk, "_fused_score": score})

    scored.sort(key=lambda c: c["_fused_score"], reverse=True)
    return scored[:top_k]
