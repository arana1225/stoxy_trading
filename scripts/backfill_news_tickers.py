"""Backfill ticker tags on existing news_items / filings (Part 1 Fix 1).

Re-runs the deterministic NSE alias tagger over rows already in the store and
*unions* the result into the `tickers` column. Additive and idempotent: existing
tags are preserved, re-running changes nothing once converged.

Usage:
    python -m scripts.backfill_news_tickers --dry-run     # report only
    python -m scripts.backfill_news_tickers               # apply
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from services.news_pipeline.ticker_tagger import tag as tag_text

_DB_PATH = Path(__file__).parent.parent / "storage" / "stoxy.db"


def _parse_tickers(raw) -> list[str]:
    try:
        v = json.loads(raw) if raw else []
        return [str(t).upper() for t in v] if isinstance(v, list) else []
    except Exception:
        return []


def backfill(db_path: Path | str = _DB_PATH, dry_run: bool = False) -> dict:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    summary: dict[str, dict] = {}
    try:
        for table in ("news_items", "filings"):
            rows = conn.execute(
                f"SELECT id, title, excerpt, tickers FROM {table}"
            ).fetchall()
            total = len(rows)
            tagged_before = 0
            changed = 0
            tagged_after = 0
            for r in rows:
                existing = _parse_tickers(r["tickers"])
                if existing:
                    tagged_before += 1
                found = tag_text(r["title"] or "", r["excerpt"] or "")
                merged = list(existing)
                for t in found:
                    if t not in merged:
                        merged.append(t)
                if merged:
                    tagged_after += 1
                if merged != existing:
                    changed += 1
                    if not dry_run:
                        conn.execute(
                            f"UPDATE {table} SET tickers = ? WHERE id = ?",
                            (json.dumps(merged), r["id"]),
                        )
            if not dry_run:
                conn.commit()
            summary[table] = {
                "total": total,
                "tagged_before": tagged_before,
                "tagged_after": tagged_after,
                "rows_changed": changed,
            }
    finally:
        conn.close()
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="report only, do not write")
    args = ap.parse_args()
    summary = backfill(dry_run=args.dry_run)
    mode = "DRY-RUN" if args.dry_run else "APPLIED"
    print(f"[backfill_news_tickers] {mode}")
    for table, s in summary.items():
        pct_before = 100 * s["tagged_before"] / s["total"] if s["total"] else 0
        pct_after = 100 * s["tagged_after"] / s["total"] if s["total"] else 0
        print(
            f"  {table}: {s['total']} rows | tagged {s['tagged_before']} "
            f"({pct_before:.0f}%) -> {s['tagged_after']} ({pct_after:.0f}%) "
            f"| {s['rows_changed']} changed"
        )


if __name__ == "__main__":
    main()
