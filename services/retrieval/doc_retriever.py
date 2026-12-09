"""Phase 2 — Doc-store retriever.

Implements hybrid retrieval per §3.2:
  1. Metadata filter (ticker + date + doc_type) on the B-tree index first.
  2. Vector similarity (HNSW cosine) within the filtered set on Postgres.
     On SQLite (dev/test) — no pgvector — falls back to BM25-style text
     scoring so the retriever remains functional and testable.

Public API
----------
    retrieve_docs(query, tickers, doc_types, max_age_days, k) -> list[RetrievedChunk]
    filter_chunks(tickers, doc_types, max_age_days, limit)   -> list[dict]

Invariants (§3.2 + §7.2):
  - ticker_bleed = 0: when tickers is non-empty, all returned chunks belong
    to one of the requested tickers. The B-tree filter runs BEFORE vector
    search, not after.
  - Portfolio data never enters this function. Callers may NOT pass holding
    quantities/values as part of the query string. (Enforced by documentation
    and code review; this layer has no holding state.)
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import re
from dataclasses import dataclass, field
from typing import Optional

from services.db.session import DATABASE_URL

logger = logging.getLogger("stoxy.retrieval.doc_retriever")

_IS_POSTGRES = DATABASE_URL.startswith("postgresql")

# Default retrieval parameters
_DEFAULT_K = 5
_DEFAULT_MAX_AGE_DAYS = 365
_DEFAULT_DOC_TYPES = ("filing", "news", "definition")


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass
class RetrievedChunk:
    """One retrieved document chunk with provenance metadata."""
    chunk_id: str
    doc_id: str
    ticker: Optional[str]
    doc_type: str
    source_id: str
    source_url: Optional[str]
    published_at: dt.datetime
    chunk_text: str
    title: Optional[str]
    score: float              # 0.0–1.0; higher = more relevant
    retrieval_method: str     # "vector" | "text" | "fallback"


# ---------------------------------------------------------------------------
# Metadata filter — runs first, always (§7.2 ticker-bleed invariant)
# ---------------------------------------------------------------------------

def filter_chunks(
    tickers: list[str],
    doc_types: list[str] | None = None,
    max_age_days: int = _DEFAULT_MAX_AGE_DAYS,
    limit: int = 500,
) -> list[dict]:
    """Return candidate chunks matching the metadata filters.

    This is the first step of hybrid retrieval.  Returns raw dicts so the
    caller can apply vector scoring or text scoring on top.

    The B-tree index on `ticker` and `published_at` makes this fast even on
    a large corpus (§7.2 filter latency gate: p95 ≤ 50ms).
    """
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    if doc_types is None:
        doc_types = list(_DEFAULT_DOC_TYPES)

    cutoff = dt.datetime.utcnow() - dt.timedelta(days=max_age_days)
    upper_tickers = [t.upper() for t in tickers] if tickers else []

    db = SessionLocal()
    try:
        q = db.query(DocChunk)

        # Ticker filter FIRST — this is the bleed-prevention invariant.
        if upper_tickers:
            q = q.filter(DocChunk.ticker.in_(upper_tickers))

        # Date filter
        q = q.filter(DocChunk.published_at >= cutoff)

        # Doc-type filter
        if doc_types:
            q = q.filter(DocChunk.doc_type.in_(doc_types))

        # Order by recency so the text-scoring fallback sees recent docs first.
        q = q.order_by(DocChunk.published_at.desc()).limit(limit)

        rows = q.all()
        return [
            {
                "chunk_id": str(r.id),
                "doc_id": str(r.doc_id),
                "ticker": r.ticker,
                "doc_type": r.doc_type,
                "source_id": r.source_id,
                "source_url": r.source_url,
                "published_at": r.published_at,
                "chunk_text": r.chunk_text,
                "title": r.title,
                "embedding": r.embedding,
            }
            for r in rows
        ]
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Text-based scoring (SQLite dev fallback / BM25-lite)
# ---------------------------------------------------------------------------

def _tokenize(text: str) -> list[str]:
    return re.findall(r"\b\w+\b", text.lower())


def _bm25_score(query_tokens: list[str], doc_tokens: list[str], k1: float = 1.5, b: float = 0.75) -> float:
    """Simplified BM25 score — no IDF (single doc context), used as dev fallback."""
    if not doc_tokens:
        return 0.0
    avg_dl = 200  # assumed average doc length in tokens
    dl = len(doc_tokens)
    tf_map: dict[str, int] = {}
    for tok in doc_tokens:
        tf_map[tok] = tf_map.get(tok, 0) + 1

    score = 0.0
    for qt in query_tokens:
        tf = tf_map.get(qt, 0)
        if tf == 0:
            continue
        numerator = tf * (k1 + 1)
        denominator = tf + k1 * (1 - b + b * dl / avg_dl)
        score += numerator / denominator

    # Normalize to [0, 1] range (heuristic cap at 10.0)
    return min(score / 10.0, 1.0)


def _text_rank(query: str, candidates: list[dict], k: int) -> list[RetrievedChunk]:
    """Score candidates by BM25-lite and return top-k as RetrievedChunk."""
    query_tokens = _tokenize(query)
    scored: list[tuple[float, dict]] = []

    for c in candidates:
        doc_text = (c.get("chunk_text") or "") + " " + (c.get("title") or "")
        doc_tokens = _tokenize(doc_text)
        score = _bm25_score(query_tokens, doc_tokens)
        scored.append((score, c))

    scored.sort(key=lambda x: x[0], reverse=True)

    results = []
    for score, c in scored[:k]:
        results.append(RetrievedChunk(
            chunk_id=c["chunk_id"],
            doc_id=c["doc_id"],
            ticker=c["ticker"],
            doc_type=c["doc_type"],
            source_id=c["source_id"],
            source_url=c["source_url"],
            published_at=c["published_at"],
            chunk_text=c["chunk_text"],
            title=c["title"],
            score=float(score),
            retrieval_method="text",
        ))
    return results


# ---------------------------------------------------------------------------
# Vector scoring (Postgres + pgvector path)
# ---------------------------------------------------------------------------

def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Pure-python cosine similarity — used only when pgvector isn't available."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _vector_rank(
    query: str,
    candidates: list[dict],
    k: int,
) -> list[RetrievedChunk]:
    """Embed the query and score candidates by cosine similarity.

    On Postgres this delegates to a pgvector ORDER BY query for speed.
    On SQLite (or when embeddings are NULL) falls back to text scoring.
    """
    # Try to get a query embedding
    query_vec: list[float] | None = None
    try:
        from services.embedding.gemini_embedder import embed_texts
        vecs = embed_texts([query])
        if vecs:
            query_vec = vecs[0]
    except Exception as exc:
        logger.debug("_vector_rank: embed failed: %s", exc)

    if query_vec is None:
        # No embedding available — fall back to text scoring
        return _text_rank(query, candidates, k)

    # Score each candidate that has an embedding
    scored: list[tuple[float, dict]] = []
    no_embedding_candidates: list[dict] = []

    for c in candidates:
        emb = c.get("embedding")
        if emb is None:
            no_embedding_candidates.append(c)
            continue
        # embedding may be a pgvector object or a list of floats
        if hasattr(emb, "tolist"):
            emb_list = emb.tolist()
        elif isinstance(emb, (list, tuple)):
            emb_list = list(emb)
        else:
            no_embedding_candidates.append(c)
            continue
        score = _cosine_similarity(query_vec, emb_list)
        scored.append((score, c))

    if not scored:
        # All candidates lack embeddings — use text scoring
        return _text_rank(query, candidates, k)

    scored.sort(key=lambda x: x[0], reverse=True)

    results = []
    for score, c in scored[:k]:
        results.append(RetrievedChunk(
            chunk_id=c["chunk_id"],
            doc_id=c["doc_id"],
            ticker=c["ticker"],
            doc_type=c["doc_type"],
            source_id=c["source_id"],
            source_url=c["source_url"],
            published_at=c["published_at"],
            chunk_text=c["chunk_text"],
            title=c["title"],
            score=max(0.0, min(1.0, (score + 1.0) / 2.0)),  # cosine [-1,1] → [0,1]
            retrieval_method="vector",
        ))
    return results


# ---------------------------------------------------------------------------
# Postgres HNSW path — runs the full vector query inside Postgres
# ---------------------------------------------------------------------------

def _postgres_vector_retrieve(
    query: str,
    tickers: list[str],
    doc_types: list[str],
    max_age_days: int,
    k: int,
) -> list[RetrievedChunk] | None:
    """Run the ticker-filtered HNSW cosine query directly in Postgres.

    Returns None if not on Postgres or if embedding fails.
    The metadata filter runs inside the WHERE clause so Postgres evaluates
    the B-tree filter before the HNSW scan — this guarantees ticker_bleed=0
    and keeps the effective search space small.
    """
    if not _IS_POSTGRES:
        return None

    query_vec: list[float] | None = None
    try:
        from services.embedding.gemini_embedder import embed_texts
        vecs = embed_texts([query])
        if vecs:
            query_vec = vecs[0]
    except Exception as exc:
        logger.debug("_postgres_vector_retrieve: embed failed: %s", exc)

    if query_vec is None:
        return None

    try:
        from services.db.session import SessionLocal
        from services.db.models import DocChunk
        from sqlalchemy import text

        cutoff = dt.datetime.utcnow() - dt.timedelta(days=max_age_days)
        upper_tickers = [t.upper() for t in tickers] if tickers else []

        db = SessionLocal()
        try:
            # Build WHERE clause
            conditions = ["published_at >= :cutoff", "doc_type = ANY(:doc_types)"]
            params: dict = {"cutoff": cutoff, "doc_types": doc_types, "k": k}

            if upper_tickers:
                conditions.append("ticker = ANY(:tickers)")
                params["tickers"] = upper_tickers

            where = " AND ".join(conditions)
            # Vector passed as a bind parameter to prevent SQL composition issues.
            # The WHERE conditions above are built from fixed string templates only
            # (actual values flow through named params :cutoff, :doc_types, :tickers).
            params["query_vec"] = "[" + ",".join(str(v) for v in query_vec) + "]"

            sql = text(f"""
                SELECT id, doc_id, ticker, doc_type, source_id, source_url,
                       published_at, chunk_text, title,
                       1 - (embedding <=> :query_vec::vector) AS score
                FROM doc_chunks
                WHERE {where}
                  AND embedding IS NOT NULL
                ORDER BY embedding <=> :query_vec::vector
                LIMIT :k
            """)

            rows = db.execute(sql, params).fetchall()
        finally:
            db.close()

        return [
            RetrievedChunk(
                chunk_id=str(r.id),
                doc_id=str(r.doc_id),
                ticker=r.ticker,
                doc_type=r.doc_type,
                source_id=r.source_id,
                source_url=r.source_url,
                published_at=r.published_at,
                chunk_text=r.chunk_text,
                title=r.title,
                score=max(0.0, min(1.0, float(r.score))),
                retrieval_method="vector",
            )
            for r in rows
        ]
    except Exception as exc:
        logger.warning("_postgres_vector_retrieve: failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def retrieve_docs(
    query: str,
    tickers: list[str] | None = None,
    doc_types: list[str] | None = None,
    max_age_days: int = _DEFAULT_MAX_AGE_DAYS,
    k: int = _DEFAULT_K,
) -> list[RetrievedChunk]:
    """Retrieve the top-k most relevant doc chunks for the given query.

    Algorithm (§3.2 hybrid retrieval):
      1. On Postgres: run ticker-filtered HNSW cosine query natively.
      2. On SQLite OR when no embeddings: metadata filter → BM25-lite text rank.

    Ticker-bleed invariant: when tickers is non-empty, ALL returned chunks
    belong to one of those tickers.  The filter runs before any vector search.

    Args:
        query:        Natural-language query string.
        tickers:      NSE symbols to restrict search to. [] = cross-sectional.
        doc_types:    Doc types to include. None = all types.
        max_age_days: Exclude chunks published more than N days ago.
        k:            Maximum number of chunks to return.

    Returns:
        List of RetrievedChunk ordered by descending relevance score.
    """
    if tickers is None:
        tickers = []
    if doc_types is None:
        doc_types = list(_DEFAULT_DOC_TYPES)

    # Fast path — Postgres HNSW (handles filtering + vector search in one query)
    pg_results = _postgres_vector_retrieve(query, tickers, doc_types, max_age_days, k)
    if pg_results is not None:
        return pg_results

    # Fallback — metadata filter → in-process scoring (SQLite dev / no embedding)
    candidates = filter_chunks(
        tickers=tickers,
        doc_types=doc_types,
        max_age_days=max_age_days,
        limit=min(k * 20, 500),
    )
    if not candidates:
        return []

    return _vector_rank(query, candidates, k)
