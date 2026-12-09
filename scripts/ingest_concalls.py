"""Concall transcript ingestion runner — Part 2 (live scrape + embed).

Loads .env FIRST so DATABASE_URL (Supabase Postgres) + GEMINI_API_KEY are active
before the DB/embedding modules import.

Usage:
    python -m scripts.ingest_concalls --symbols TCS,INFY --max 2 --dry-run
    python -m scripts.ingest_concalls --symbols TCS --max 2          # scrape + embed
"""
from __future__ import annotations

import argparse

# Activate real DATABASE_URL / GEMINI_API_KEY before importing services.*
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", required=True, help="comma-separated NSE tickers")
    ap.add_argument("--max", type=int, default=2, help="max transcripts per symbol")
    ap.add_argument("--dry-run", action="store_true",
                    help="scrape + parse + extract text only; no embed/DB write")
    args = ap.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    from services.db.session import DATABASE_URL
    backend = "postgres" if DATABASE_URL.startswith("postgresql") else "sqlite"
    print(f"[ingest_concalls] backend={backend} dry_run={args.dry_run} symbols={symbols}")

    from stocks.data_ingestion.fetch_concalls import fetch_concalls
    import requests
    sess = requests.Session()

    if args.dry_run:
        for sym in symbols:
            docs = fetch_concalls(sym, session=sess, max_transcripts=args.max)
            print(f"  {sym}: {len(docs)} transcripts parsed")
            for d in docs:
                print(f"     - {d['title']} | {len(d['text'])} chars | {d['source_url'][:70]}")
        return

    from services.embedding.ingest import chunk_and_upsert
    for sym in symbols:
        docs = fetch_concalls(sym, session=sess, max_transcripts=args.max)
        n = chunk_and_upsert(docs) if docs else 0
        print(f"  {sym}: {len(docs)} transcripts -> {n} chunks upserted to doc_chunks")


if __name__ == "__main__":
    main()
