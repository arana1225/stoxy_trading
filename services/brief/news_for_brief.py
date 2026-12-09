"""Bucket safety-filtered news + filings for the Daily Brief.

Buckets: general, economy, corporate, watchlist (holdings ∪ user_watchlist).
Only items with safety_class IN ('clean', 'suspicious') are surfaced.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

logger = logging.getLogger("stoxy.brief.news_for_brief")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = str(_REPO_ROOT / "storage" / "stoxy.db")
_LIMIT = 8


def _parse_tickers(raw: str) -> list[str]:
    try:
        return [str(t).upper() for t in json.loads(raw or "[]")]
    except Exception:
        return []


def _watchlist_symbols(conn: sqlite3.Connection, user_id: str) -> set[str]:
    try:
        rows = conn.execute(
            "SELECT symbol FROM user_watchlist WHERE user_id = ?", (user_id,)
        ).fetchall()
        return {str(r[0]).upper() for r in rows}
    except Exception:
        return set()


def get_news_for_brief(user_id: str, symbols: list[str]) -> dict[str, list[dict[str, Any]]]:
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    out: dict[str, list[dict]] = {"general": [], "economy": [], "corporate": [], "watchlist": []}
    try:
        watch = {s.upper() for s in symbols} | _watchlist_symbols(conn, user_id)

        news = conn.execute(
            "SELECT title, excerpt, source_url, published_at, tickers, event_type "
            "FROM news_items WHERE safety_class IN ('clean', 'suspicious') ORDER BY published_at DESC LIMIT 100"
        ).fetchall()
        for r in news:
            item = {
                "title": r["title"],
                "excerpt": r["excerpt"],
                "source": r["source_url"],
                "published_at": r["published_at"],
            }
            tickers = set(_parse_tickers(r["tickers"]))
            if tickers & watch:
                out["watchlist"].append(item)
            elif r["event_type"] == "economy":
                out["economy"].append(item)
            else:
                out["general"].append(item)

        filings = conn.execute(
            "SELECT title, excerpt, source_url, published_at, tickers "
            "FROM filings WHERE safety_class IN ('clean', 'suspicious') ORDER BY published_at DESC LIMIT 50"
        ).fetchall()
        for r in filings:
            out["corporate"].append({
                "title": r["title"],
                "excerpt": r["excerpt"],
                "source": r["source_url"],
                "published_at": r["published_at"],
            })
    except Exception as exc:
        logger.warning("get_news_for_brief failed: %s", exc)
    finally:
        conn.close()

    return {k: v[:_LIMIT] for k, v in out.items()}
