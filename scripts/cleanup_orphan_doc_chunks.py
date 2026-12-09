"""Remove orphan news/filing chunks from doc_chunks (one-off cleanup).

Background: before the embed-bridge fix, `embed_doc_chunks` keyed the embed
`source_id` on the FEED NAME (finnhub_general, businessline, …), so the idempotent
upsert collapsed all items onto a few rows. The bridge now uses each item's unique
sha id, so every *fresh* news/filing chunk has a 32-hex `source_id`. Anything else
in news/filing is a stale collapsed row or a leftover test fixture (test,
store-raw-*, no-upload-*) — safe to delete. Concall + fresh rows are never touched.

Usage:
    python -m scripts.cleanup_orphan_doc_chunks            # dry-run (lists only)
    python -m scripts.cleanup_orphan_doc_chunks --apply    # delete
"""
from __future__ import annotations

import argparse
import re

# Load .env so DATABASE_URL targets the real (Postgres) store, not local SQLite.
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

_SHA = re.compile(r"^[0-9a-f]{32}$")  # fresh rows: source_id == news_items/filings sha id


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="delete (default: dry-run)")
    args = ap.parse_args()

    from services.db.session import SessionLocal, DATABASE_URL
    from services.db.models import DocChunk

    backend = "postgres" if DATABASE_URL.startswith("postgresql") else "sqlite"
    db = SessionLocal()
    try:
        rows = db.query(DocChunk).filter(DocChunk.doc_type.in_(["news", "filing"])).all()
        orphans = [r for r in rows if not _SHA.match(r.source_id or "")]
        print(f"[cleanup_orphan_doc_chunks] backend={backend} "
              f"news/filing={len(rows)} fresh={len(rows) - len(orphans)} orphans={len(orphans)}")
        for r in orphans:
            print(f"   ORPHAN [{r.doc_type}] source_id={r.source_id!r} title={(r.title or '')[:45]!r}")

        if not args.apply:
            print("\nDRY-RUN — re-run with --apply to delete the rows above.")
            return

        ids = [r.id for r in orphans]
        n = db.query(DocChunk).filter(DocChunk.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
        print(f"\nAPPLIED — deleted {n} orphan rows.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
