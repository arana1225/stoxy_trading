#!/usr/bin/env python3
"""
Wave 0B.W4 — doc-chunk embedding job.

Usage:
    python -m scripts.embed_doc_chunks [--source news|filing|definition] [--limit N]

Reads raw documents from the legacy SQLite FTS5 tables (news_items, filings,
definitions), chunks + embeds each via Gemini text-embedding-004, and upserts
into doc_chunks.

Run this once after Wave 0B.W3 migration to backfill embeddings.
Re-running is safe — chunk_and_upsert is idempotent on (source_id, chunk_index).

Environment:
    DATABASE_URL  — if set, targets Postgres; otherwise targets SQLite dev DB.
    GEMINI_API_KEY — required for real embeddings; without it chunks are inserted
                     with embedding=NULL (usable for ILIKE, not HNSW retrieval).
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from pathlib import Path

_REPO = Path(__file__).parent.parent
sys.path.insert(0, str(_REPO))

# Activate the configured DATABASE_URL (Supabase Postgres) before services.db imports;
# without this the embed target silently falls back to the local SQLite doc_chunks.
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger("stoxy.scripts.embed_doc_chunks")

_DB_PATH = _REPO / "storage" / "stoxy.db"


def _load_news(limit: int) -> list[dict]:
    docs = []
    try:
        conn = sqlite3.connect(str(_DB_PATH))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, title, excerpt, source_id, source_url, published_at, tickers, safety_class "
            "FROM news_items WHERE safety_class IN ('clean', 'suspicious') LIMIT ?",
            (limit,),
        ).fetchall()
        conn.close()
        for r in rows:
            docs.append({
                "doc_id": str(r["id"]),
                "ticker": (r["tickers"] or "").split(",")[0].strip().strip('"[]') or None,
                "doc_type": "news",
                # Unique per-item id (sha) — NOT r["source_id"] (the feed name, shared
                # by every item from a feed). chunk_and_upsert is idempotent on
                # (source_id, chunk_index); using the feed name collapsed all 165 items
                # onto ~4 rows, making the news corpus invisible to retrieval.
                "source_id": str(r["id"]),
                "published_at": r["published_at"],
                "title": r["title"],
                "text": f"{r['title'] or ''}\n\n{r['excerpt'] or ''}".strip(),
                "safety_class": r["safety_class"] or "clean",
            })
    except Exception as exc:
        logger.warning("Failed to load news_items: %s", exc)
    return docs


def _load_filings(limit: int) -> list[dict]:
    docs = []
    try:
        conn = sqlite3.connect(str(_DB_PATH))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, title, excerpt, source_id, source_url, published_at, tickers, safety_class "
            "FROM filings WHERE safety_class IN ('clean', 'suspicious') LIMIT ?",
            (limit,),
        ).fetchall()
        conn.close()
        for r in rows:
            docs.append({
                "doc_id": str(r["id"]),
                "ticker": (r["tickers"] or "").split(",")[0].strip().strip('"[]') or None,
                "doc_type": "filing",
                "source_id": str(r["id"]),  # unique per-item id, not the feed name (see _load_news)
                "published_at": r["published_at"],
                "title": r["title"],
                "text": f"{r['title'] or ''}\n\n{r['excerpt'] or ''}".strip(),
                "safety_class": r["safety_class"] or "clean",
            })
    except Exception as exc:
        logger.warning("Failed to load filings: %s", exc)
    return docs


def _load_definitions(limit: int) -> list[dict]:
    docs = []
    try:
        conn = sqlite3.connect(str(_DB_PATH))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, term, body, slug FROM definitions LIMIT ?",
            (limit,),
        ).fetchall()
        conn.close()
        for r in rows:
            docs.append({
                "doc_id": str(r["id"]),
                "ticker": None,
                "doc_type": "definition",
                "source_id": f"definition:{r['slug'] or r['id']}",
                "published_at": None,
                "title": r["term"],
                "text": f"{r['term']}: {r['body'] or ''}".strip(),
            })
    except Exception as exc:
        logger.warning("Failed to load definitions: %s", exc)
    return docs


def main() -> None:
    parser = argparse.ArgumentParser(description="Chunk + embed SQLite docs into doc_chunks")
    parser.add_argument(
        "--source",
        choices=["news", "filing", "definition", "all"],
        default="all",
        help="Which source table to process (default: all)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=500,
        help="Max rows to process per source (default: 500)",
    )
    args = parser.parse_args()

    from services.embedding.ingest import chunk_and_upsert

    docs: list[dict] = []
    if args.source in ("news", "all"):
        news_docs = _load_news(args.limit)
        logger.info("Loaded %d news documents", len(news_docs))
        docs.extend(news_docs)
    if args.source in ("filing", "all"):
        filing_docs = _load_filings(args.limit)
        logger.info("Loaded %d filing documents", len(filing_docs))
        docs.extend(filing_docs)
    if args.source in ("definition", "all"):
        def_docs = _load_definitions(args.limit)
        logger.info("Loaded %d definition documents", len(def_docs))
        docs.extend(def_docs)

    if not docs:
        logger.info("No documents to process — exiting")
        return

    logger.info("Processing %d total documents...", len(docs))
    total = chunk_and_upsert(docs)
    logger.info("Done — upserted %d doc_chunk rows", total)


if __name__ == "__main__":
    main()
