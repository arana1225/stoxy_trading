"""
Tier-2 Search — P1.8.8 / Wave 0B.W3
--------------------------------------
On SQLite (dev, no DATABASE_URL): uses FTS5 MATCH queries against the
legacy news_items, filings, definitions tables.

On Postgres (prod, DATABASE_URL set): queries the doc_chunks table via
full-text ILIKE search. Vector (HNSW) retrieval will be wired in Wave
0B.W4 once embeddings are populated. Until then, ILIKE gives correct
results for non-empty tables and degrades gracefully (empty list) when
the table has not been populated yet.

Public API (unchanged across both backends)
-------------------------------------------
    search_news(query, tickers, since_hours) -> list[dict]
    search_filings(query, ticker, since_days) -> list[dict]
    lookup_definition(term) -> list[dict]

All functions return [] on any error — never raise.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from services.db.session import DATABASE_URL

logger = logging.getLogger("stoxy.retrieval.tier2_search")

_IS_POSTGRES = DATABASE_URL.startswith("postgresql")
_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"
_MAX_RESULTS = 20  # raw results before fusion re-ranks to top-6


# ---------------------------------------------------------------------------
# SQLite helpers (legacy FTS5 path)
# ---------------------------------------------------------------------------

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _row_to_dict(row: sqlite3.Row, table: str) -> dict:
    d = dict(row)
    d["_source_table"] = table
    return d


def _fts5_escape(text: str) -> str:
    cleaned = text.replace('"', '').replace("'", "").replace("*", "").strip()
    words = cleaned.split()
    if not words:
        return '""'
    if len(words) == 1:
        return words[0]
    return f'"{" ".join(words)}"'


def _tickers_fts_clause(tickers: list[str]) -> str:
    if not tickers:
        return ""
    return " OR ".join(t for t in tickers)


def _news_search_terms(query: str, tickers: list[str]) -> list[str]:
    """Search terms for a news query, backend-agnostic.

    With tickers, expand to the company's curated aliases (symbol → "Tata
    Consultancy Services", "TCS", …) so a name-bodied article matches a symbol
    query — the symbol intent is the signal, not the stopwordy query text. With
    no/unknown tickers, fall back to the raw query. Used by both the SQLite FTS5
    path (_build_news_match) and the Postgres ILIKE path (_pg_search_news).
    """
    from services.news_pipeline.ticker_tagger import aliases_for

    terms: list[str] = []
    seen: set[str] = set()
    for t in tickers or []:
        for alias in aliases_for(t):
            key = alias.lower()
            if alias and key not in seen:
                seen.add(key)
                terms.append(alias)
    return terms if terms else [query]


def _build_news_match(query: str, tickers: list[str]) -> str:
    """FTS5 MATCH expression from the shared news terms (alias-expanded)."""
    parts: list[str] = []
    for term in _news_search_terms(query, tickers):
        p = _fts5_escape(term)
        if p and p != '""':
            parts.append(p)
    return " OR ".join(parts) if parts else ""


# Columns selected by both news retrieval paths (FTS match + tag-LIKE) — same shape.
_NEWS_COLS = (
    "n.id AS chunk_id, n.title, n.excerpt, n.source_id, n.source_url, "
    "n.published_at, n.tickers, n.sectors, n.event_type, n.safety_class"
)


# ---------------------------------------------------------------------------
# Postgres helper: convert a DocChunk ORM row to the same dict shape
# ---------------------------------------------------------------------------

def _safety_ok(DocChunk):
    """Retrieval safety filter: clean/suspicious OR NULL. NULL means the chunk was
    embedded from an already-sanitised source (news_items/filings/transcripts) before
    safety_class was carried through — treating it as excluded silently hid every
    embedded chunk from production retrieval. The output guard still gates the answer."""
    from sqlalchemy import or_
    return or_(
        DocChunk.safety_class.is_(None),
        DocChunk.safety_class.in_(["clean", "suspicious"]),
    )


def _chunk_row_to_dict(row, source_table: str) -> dict:
    """Convert a DocChunk ORM object to the canonical result dict."""
    return {
        "chunk_id": str(row.id),
        "title": row.title,
        "excerpt": row.chunk_text[:400] if row.chunk_text else "",
        "source_id": row.source_id,
        "source_url": row.source_url,
        "published_at": row.published_at.isoformat() if row.published_at else None,
        "tickers": row.ticker,
        "sectors": row.sectors,
        "event_type": row.event_type,
        "safety_class": row.safety_class,
        "_score": None,
        "_source_table": source_table,
    }


# ---------------------------------------------------------------------------
# Postgres search path (ILIKE — vector path added in Wave 0B.W4)
# ---------------------------------------------------------------------------

def _pg_search_news(
    query: str,
    tickers: Optional[list[str]] = None,
    since_hours: int = 48,
) -> list[dict]:
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    from sqlalchemy import or_

    since_dt = datetime.now(timezone.utc) - timedelta(hours=since_hours)
    tickers = tickers or []

    try:
        db = SessionLocal()
        try:
            # Alias-expanded match: a "TCS" query matches a chunk whose text says
            # "Tata Consultancy …", and also any chunk tagged to the symbol. Mirrors
            # the SQLite FTS path so Fix 1 works on the production (Postgres) store.
            terms = _news_search_terms(query, tickers)
            text_match = [DocChunk.chunk_text.ilike(f"%{term}%") for term in terms]
            match_clauses = list(text_match)
            if tickers:
                match_clauses.append(DocChunk.ticker.in_([t.upper() for t in tickers]))

            q = db.query(DocChunk).filter(
                DocChunk.doc_type == "news",
                _safety_ok(DocChunk),
                or_(*match_clauses),
            )
            if since_dt:
                q = q.filter(
                    or_(
                        DocChunk.published_at.is_(None),
                        DocChunk.published_at >= since_dt,
                    )
                )
            rows = q.order_by(DocChunk.published_at.desc().nulls_last()).limit(_MAX_RESULTS).all()
        finally:
            db.close()
        results = [_chunk_row_to_dict(r, "doc_chunks") for r in rows]
        logger.debug("_pg_search_news: query=%r → %d rows", query, len(results))
        return results
    except Exception as exc:
        logger.warning("_pg_search_news failed (query=%r): %s", query, exc)
        return []


def _pg_search_filings(
    query: str,
    ticker: Optional[str] = None,
    since_days: int = 90,
) -> list[dict]:
    from services.db.session import SessionLocal
    from services.db.models import DocChunk
    from sqlalchemy import or_

    since_dt = datetime.now(timezone.utc) - timedelta(days=since_days)

    try:
        db = SessionLocal()
        try:
            q = db.query(DocChunk).filter(
                DocChunk.doc_type == "filing",
                _safety_ok(DocChunk),
                DocChunk.chunk_text.ilike(f"%{query}%"),
            )
            if ticker:
                q = q.filter(DocChunk.ticker == ticker.upper())
            q = q.filter(
                or_(
                    DocChunk.published_at.is_(None),
                    DocChunk.published_at >= since_dt,
                )
            )
            rows = q.order_by(DocChunk.published_at.desc().nulls_last()).limit(_MAX_RESULTS).all()
        finally:
            db.close()
        results = [_chunk_row_to_dict(r, "doc_chunks") for r in rows]
        logger.debug("_pg_search_filings: query=%r ticker=%r → %d rows", query, ticker, len(results))
        return results
    except Exception as exc:
        logger.warning("_pg_search_filings failed (query=%r): %s", query, exc)
        return []


def _pg_lookup_definition(term: str) -> list[dict]:
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    try:
        db = SessionLocal()
        try:
            rows = db.query(DocChunk).filter(
                DocChunk.doc_type == "definition",
                DocChunk.chunk_text.ilike(f"%{term}%"),
            ).limit(5).all()
        finally:
            db.close()
        results = [_chunk_row_to_dict(r, "doc_chunks") for r in rows]
        logger.debug("_pg_lookup_definition: term=%r → %d rows", term, len(results))
        return results
    except Exception as exc:
        logger.warning("_pg_lookup_definition failed (term=%r): %s", term, exc)
        return []


# ---------------------------------------------------------------------------
# SQLite FTS5 path (unchanged from original)
# ---------------------------------------------------------------------------

def _fts5_search_news(
    query: str,
    tickers: Optional[list[str]] = None,
    since_hours: int = 48,
) -> list[dict]:
    tickers = tickers or []
    since_dt = (datetime.now(timezone.utc) - timedelta(hours=since_hours)).isoformat()
    match_expr = _build_news_match(query, tickers)

    try:
        conn = _get_conn()
        try:
            by_id: dict[str, sqlite3.Row] = {}

            # 1. Full-text path — alias-expanded when tickers are present, so a
            #    "Tata Consultancy …" headline matches a TCS query.
            if match_expr:
                rows = conn.execute(
                    f"""
                    SELECT {_NEWS_COLS}, bm25(news_items) AS _score
                    FROM news_items n
                    WHERE news_items MATCH ?
                      AND n.published_at >= ?
                      AND n.safety_class IN ('clean', 'suspicious')
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (match_expr, since_dt, _MAX_RESULTS),
                ).fetchall()
                for r in rows:
                    by_id[r["chunk_id"]] = r

            # 2. Tag fallback — rows tagged with the symbol whose text carries no
            #    alias (e.g. NSE/yfinance-tagged) are invisible to MATCH because the
            #    tickers column is UNINDEXED. Retrieve them by stored tag.
            if tickers:
                clauses, params = [], []
                for t in tickers:
                    clauses.append("n.tickers LIKE ?")
                    params.append(f'%"{t.upper()}"%')
                rows = conn.execute(
                    f"""
                    SELECT {_NEWS_COLS}, NULL AS _score
                    FROM news_items n
                    WHERE ({" OR ".join(clauses)})
                      AND n.published_at >= ?
                      AND n.safety_class IN ('clean', 'suspicious')
                    ORDER BY n.published_at DESC
                    LIMIT ?
                    """,
                    (*params, since_dt, _MAX_RESULTS),
                ).fetchall()
                for r in rows:
                    by_id.setdefault(r["chunk_id"], r)

            results = [_row_to_dict(r, "news_items") for r in by_id.values()][:_MAX_RESULTS]
            logger.debug("_fts5_search_news: query=%r tickers=%r → %d rows",
                         query, tickers, len(results))
            return results
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("_fts5_search_news failed (query=%r): %s", query, exc)
        return []


def _fts5_search_filings(
    query: str,
    ticker: Optional[str] = None,
    since_days: int = 90,
) -> list[dict]:
    since_dt = (datetime.now(timezone.utc) - timedelta(days=since_days)).isoformat()
    q_escaped = _fts5_escape(query)

    try:
        conn = _get_conn()
        try:
            if ticker:
                ticker_upper = ticker.upper()
                rows = conn.execute(
                    """
                    SELECT
                        f.id          AS chunk_id,
                        f.title,
                        f.excerpt,
                        f.source_id,
                        f.source_url,
                        f.published_at,
                        f.tickers,
                        f.event_type,
                        f.safety_class,
                        bm25(filings) AS _score
                    FROM filings f
                    WHERE filings MATCH ?
                      AND f.published_at >= ?
                      AND f.safety_class IN ('clean', 'suspicious')
                      AND (f.tickers LIKE ? OR f.tickers LIKE ? OR f.tickers LIKE ?)
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (
                        q_escaped,
                        since_dt,
                        f'%"{ticker_upper}"%',
                        f'["{ticker_upper}"]',
                        f'%{ticker_upper}%',
                        _MAX_RESULTS,
                    ),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT
                        f.id          AS chunk_id,
                        f.title,
                        f.excerpt,
                        f.source_id,
                        f.source_url,
                        f.published_at,
                        f.tickers,
                        f.event_type,
                        f.safety_class,
                        bm25(filings) AS _score
                    FROM filings f
                    WHERE filings MATCH ?
                      AND f.published_at >= ?
                      AND f.safety_class IN ('clean', 'suspicious')
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (q_escaped, since_dt, _MAX_RESULTS),
                ).fetchall()

            results = [_row_to_dict(r, "filings") for r in rows]
            logger.debug("_fts5_search_filings: query=%r ticker=%r → %d rows", query, ticker, len(results))
            return results
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("_fts5_search_filings failed (query=%r): %s", query, exc)
        return []


def _fts5_lookup_definition(term: str) -> list[dict]:
    # Build two query forms: phrase match (strict) and OR-joined words (broad).
    # OR-joined fallback handles abbreviations like "PE" (2-char tokens are
    # dropped by the porter tokenizer, but neighbouring words still match).
    cleaned = term.replace('"', "").replace("'", "").replace("*", "").strip()
    words = [w for w in cleaned.split() if len(w) >= 3]
    q_phrase = _fts5_escape(term)
    q_or = " OR ".join(words) if words else q_phrase

    def _run(q: str) -> list[dict]:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """
                SELECT
                    d.id          AS chunk_id,
                    d.term,
                    d.body        AS definition,
                    d.slug,
                    d.updated_at,
                    bm25(definitions) AS _score
                FROM definitions d
                WHERE definitions MATCH ?
                ORDER BY rank
                LIMIT 5
                """,
                (q,),
            ).fetchall()
            return [_row_to_dict(r, "definitions") for r in rows]
        finally:
            conn.close()

    try:
        results = _run(q_phrase)
        if not results and q_or != q_phrase:
            results = _run(q_or)
        logger.debug("_fts5_lookup_definition: term=%r → %d rows", term, len(results))
        return results
    except Exception as exc:
        logger.warning("_fts5_lookup_definition failed (term=%r): %s", term, exc)
        return []


# ---------------------------------------------------------------------------
# Concall (earnings-call) retrieval — doc_chunks(doc_type='concall') only.
# Lives in doc_chunks on both backends (no FTS5 table), so it always goes through
# the DocChunk ORM. ILIKE match now; vector (HNSW) is a later upgrade.
# ---------------------------------------------------------------------------

def search_concall(query: str, ticker: Optional[str] = None, top_k: int = 6) -> list[dict]:
    """Search concall transcript chunks for a symbol. [] on any error.

    A multi-word query is OR'd over its content words (≥3 chars, stopwords dropped)
    so "margin guidance" matches a passage that says "margin" or "guidance" — the
    exact phrase rarely appears verbatim in transcript prose. ILIKE for now; vector
    (HNSW) retrieval over the populated embeddings is a later upgrade.
    """
    from sqlalchemy import or_
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    _STOP = {"the", "and", "for", "what", "did", "say", "about", "with", "from",
             "this", "that", "have", "has", "their", "they", "management"}
    try:
        db = SessionLocal()
        try:
            q = db.query(DocChunk).filter(DocChunk.doc_type == "concall")
            if ticker:
                q = q.filter(DocChunk.ticker == ticker.upper())
            words = [w for w in re.findall(r"[A-Za-z0-9%]+", query or "")
                     if len(w) >= 3 and w.lower() not in _STOP]
            if words:
                q = q.filter(or_(*[DocChunk.chunk_text.ilike(f"%{w}%") for w in words]))
            rows = (
                q.order_by(DocChunk.published_at.desc())
                .limit(max(top_k, _MAX_RESULTS))
                .all()
            )
        finally:
            db.close()
        out = [_chunk_row_to_dict(r, "doc_chunks") for r in rows][:top_k]
        # Cite the transcript by its stable, human-readable source_id
        # (concall:TCS:jan-2026) rather than the row UUID — matches the prompt's
        # [src:concall:…] instruction and is robust across re-embeds.
        for d in out:
            if d.get("source_id"):
                d["chunk_id"] = d["source_id"]
        return out
    except Exception as exc:
        logger.warning("search_concall failed (ticker=%r query=%r): %s", ticker, query, exc)
        return []


# ---------------------------------------------------------------------------
# Public API — dispatches to the correct backend
# ---------------------------------------------------------------------------

def search_news(
    query: str,
    tickers: Optional[list[str]] = None,
    since_hours: int = 48,
) -> list[dict]:
    """
    Search news chunks.

    On Postgres: queries doc_chunks (doc_type='news') via ILIKE.
    On SQLite: queries news_items FTS5 table.

    Returns:
        List of dicts with chunk_id, title, excerpt, source_id, source_url,
        published_at, tickers, sectors, event_type, safety_class, _score,
        _source_table. Empty list on any error.
    """
    if _IS_POSTGRES:
        return _pg_search_news(query, tickers=tickers, since_hours=since_hours)
    return _fts5_search_news(query, tickers=tickers, since_hours=since_hours)


def search_filings(
    query: str,
    ticker: Optional[str] = None,
    since_days: int = 90,
) -> list[dict]:
    """
    Search filing chunks.

    On Postgres: queries doc_chunks (doc_type='filing') via ILIKE.
    On SQLite: queries filings FTS5 table.

    Returns:
        List of dicts with chunk_id, title, excerpt, published_at,
        tickers, event_type, safety_class, _score, _source_table.
    """
    if _IS_POSTGRES:
        return _pg_search_filings(query, ticker=ticker, since_days=since_days)
    return _fts5_search_filings(query, ticker=ticker, since_days=since_days)


def lookup_definition(term: str) -> list[dict]:
    """
    Look up a financial term.

    On Postgres: queries doc_chunks (doc_type='definition') via ILIKE.
    On SQLite: queries definitions FTS5 table.

    Returns:
        List of dicts with chunk_id, term/chunk_text, definition, _score,
        _source_table. Usually 1–3 results.
    """
    if _IS_POSTGRES:
        return _pg_lookup_definition(term)
    return _fts5_lookup_definition(term)


# ---------------------------------------------------------------------------
# SQLite FTS5 path — fundamentals
# ---------------------------------------------------------------------------

def _fts5_search_fundamentals(
    query: str,
    symbol: Optional[str] = None,
    limit: int = 3,
) -> list[dict]:
    # Use OR-joined words so multi-word queries don't demand exact phrase order.
    # Filter out short tokens (≤2 chars) that the porter tokenizer drops.
    cleaned = query.replace('"', "").replace("'", "").replace("*", "").strip()
    words = [w for w in cleaned.split() if len(w) >= 3]
    q_or = " OR ".join(words) if words else _fts5_escape(query)
    try:
        conn = _get_conn()
        try:
            if symbol:
                rows = conn.execute(
                    """
                    SELECT
                        f.id          AS chunk_id,
                        f.symbol,
                        f.as_of_date,
                        f.title,
                        f.body,
                        f.source_id,
                        bm25(fundamentals) AS _score
                    FROM fundamentals f
                    WHERE fundamentals MATCH ?
                      AND f.symbol = ?
                      AND f.safety_class IN ('clean', 'suspicious')
                    ORDER BY f.as_of_date DESC
                    LIMIT ?
                    """,
                    (q_or, symbol.upper(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT
                        f.id          AS chunk_id,
                        f.symbol,
                        f.as_of_date,
                        f.title,
                        f.body,
                        f.source_id,
                        bm25(fundamentals) AS _score
                    FROM fundamentals f
                    WHERE fundamentals MATCH ?
                      AND f.safety_class IN ('clean', 'suspicious')
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (q_or, limit),
                ).fetchall()
        finally:
            conn.close()
        return [
            {
                "chunk_id": row["chunk_id"],
                "title": row["title"],
                "excerpt": row["body"],
                "published_at": row["as_of_date"],
                "source_id": row["source_id"],
                "_score": row["_score"],
                "_source_table": "fundamentals",
            }
            for row in rows
        ]
    except Exception as exc:
        logger.warning("_fts5_search_fundamentals failed (query=%r): %s", query, exc)
        return []


def _pg_search_fundamentals(query: str, symbol: Optional[str] = None) -> list[dict]:
    """Postgres path: placeholder — doc_chunks with doc_type='fundamental'."""
    return []


def search_fundamentals(
    query: str,
    symbol: Optional[str] = None,
) -> list[dict]:
    """
    Search fundamental snapshots (P/E, revenue, ROE, etc.).

    SQLite: queries fundamentals FTS5 table.
    Postgres: queries doc_chunks (doc_type='fundamental').

    Returns list of dicts with chunk_id, title, excerpt, published_at, source_id,
    _score, _source_table. Empty list on any error.
    """
    if _IS_POSTGRES:
        return _pg_search_fundamentals(query, symbol=symbol)
    return _fts5_search_fundamentals(query, symbol=symbol)
