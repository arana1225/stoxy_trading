"""
Daily News Poller — P1.8.7
----------------------------
Single-run daily poll (Wave 1 lean: 21:30 IST, no SQS/ECS).
Fetches NSE/BSE corporate announcements + 4 Indian RSS publishers,
runs safety filter + entity extraction, writes to FTS5 tables.

Wave 1 scope:
  - Runs serially (no parallel fetch)
  - Single daily cadence (not 5-min)
  - NO social_signals (deferred to Wave 2)
  - Uses SQLite FTS5 (not pgvector)

Sources:
  S2 — NSE/BSE corporate announcements
  S4 — MoneyControl, ET Markets, LiveMint, BusinessLine RSS

Public API
----------
    run_daily_poll() -> dict   # summary: {items_fetched, items_written, items_quarantined}
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger("stoxy.news_pipeline.daily_poller")

_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"
_NSE500_PATH = Path(__file__).parent.parent.parent / "config" / "nse500_symbols.json"
_FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")
_YFINANCE_BATCH_SIZE = 60

# RSS feeds — all free, no SQS/ECS needed
_RSS_FEEDS = [
    {
        "source_id": "moneycontrol_markets",
        "url": "https://www.moneycontrol.com/rss/marketsnews.xml",
        "max_items": 80,
    },
    {
        "source_id": "et_markets",
        "url": "https://economictimes.indiatimes.com/markets/rss.cms",
        "max_items": 100,
    },
    {
        "source_id": "livemint",
        "url": "https://www.livemint.com/rss/markets",
        "max_items": 70,
    },
    {
        "source_id": "businessline",
        "url": "https://www.thehindubusinessline.com/markets/feeder/default.rss",
        "max_items": 50,
    },
]

# NSE corporate announcements endpoint (public)
_NSE_CORP_ACTIONS_URL = (
    "https://www.nseindia.com/api/corporate-announcements"
    "?index=equities&from_date={from_date}&to_date={to_date}"
)


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _to_iso(raw: str, fallback: str = "") -> str:
    """Normalise a published-at value to ISO-8601 UTC.

    Tier-2 retrieval filters `published_at >= since` as a STRING compare, so a row
    is only found inside its time window if its date is stored ISO. RSS feeds emit
    RFC-822 ("Mon, 16 Jun 2026 10:30:00 +0530") and NSE emits "16-Jun-2026 …" —
    both sort wrong against ISO. Parse them to ISO UTC; if unparseable, fall back to
    `fallback` (the retrieval/fetch time, itself ISO and recent) so the row stays
    retrievable rather than being silently excluded by the window filter.
    """
    s = str(raw or "").strip()
    if not s:
        return fallback
    from email.utils import parsedate_to_datetime
    try:
        dt = parsedate_to_datetime(s)  # RFC-822 RSS dates
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d",
        "%d-%m-%Y %H:%M:%S", "%d-%m-%Y", "%d-%b-%Y %H:%M:%S", "%d-%b-%Y", "%d %b %Y",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    # Already ISO-ish (starts with a 4-digit year) → keep; else use the fallback.
    return s if s[:4].isdigit() else fallback


def _item_sha(title: str, tickers: list[str]) -> str:
    """Dedup key: SHA-256 of normalised title + sorted tickers."""
    raw = title.lower().strip() + "|" + ",".join(sorted(t.upper() for t in tickers))
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _already_exists(conn: sqlite3.Connection, sha: str, table: str) -> bool:
    row = conn.execute(
        f"SELECT id FROM {table} WHERE id = ?", (sha,)
    ).fetchone()
    return row is not None


def _relevant_symbols(conn: sqlite3.Connection, cap: int = 60) -> list[str]:
    """Distinct symbols any user follows (watchlist ∪ holdings) — the bounded
    universe for per-company news fetches. Best-effort; [] if tables absent."""
    syms: set[str] = set()
    for sql in (
        "SELECT DISTINCT symbol FROM user_watchlist",
        "SELECT DISTINCT symbol FROM user_holdings_snapshot",
    ):
        try:
            for (s,) in conn.execute(sql).fetchall():
                if s:
                    syms.add(str(s).upper())
        except Exception:
            continue
    return sorted(syms)[:cap]


def _insert_news_item(conn: sqlite3.Connection, item: dict) -> None:
    conn.execute(
        """
        INSERT INTO news_items
            (id, source_id, source_url, published_at, retrieved_at,
             title, excerpt, tickers, sectors, event_type, safety_class)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            item["id"],
            item["source_id"],
            item.get("source_url", ""),
            _to_iso(item.get("published_at", ""), item.get("retrieved_at", "")),
            item["retrieved_at"],
            item["title"],
            item.get("excerpt", ""),
            json.dumps(item.get("tickers", [])),
            json.dumps(item.get("sectors", [])),
            item.get("event_type", "general"),
            item.get("safety_class", "clean"),
        ),
    )


def _insert_filing(conn: sqlite3.Connection, item: dict) -> None:
    conn.execute(
        """
        INSERT INTO filings
            (id, source_id, source_url, published_at, retrieved_at,
             title, excerpt, tickers, event_type, safety_class)
        VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        (
            item["id"],
            item["source_id"],
            item.get("source_url", ""),
            _to_iso(item.get("published_at", ""), item.get("retrieved_at", "")),
            item["retrieved_at"],
            item["title"],
            item.get("excerpt", ""),
            json.dumps(item.get("tickers", [])),
            item.get("event_type", "general"),
            item.get("safety_class", "clean"),
        ),
    )


# ---------------------------------------------------------------------------
# RSS fetch
# ---------------------------------------------------------------------------

def _fetch_rss(source_id: str, url: str, max_items: int) -> list[dict]:
    """Fetch and parse an RSS feed. Returns list of raw item dicts."""
    try:
        import urllib.request
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; StoxyBot/1.0; +https://stoxy.in)",
        }
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            xml_bytes = resp.read()

        root = ET.fromstring(xml_bytes)
        items = []
        for item in root.iter("item"):
            title_el = item.find("title")
            link_el = item.find("link")
            desc_el = item.find("description")
            pub_el = item.find("pubDate")

            title = (title_el.text or "").strip() if title_el is not None else ""
            link = (link_el.text or "").strip() if link_el is not None else ""
            desc = (desc_el.text or "").strip() if desc_el is not None else ""
            pub = (pub_el.text or "").strip() if pub_el is not None else ""

            # Truncate excerpt to 200 chars (compliance)
            excerpt = desc[:200] if desc else ""

            if not title:
                continue

            items.append({
                "source_id": source_id,
                "source_url": link,
                "title": title,
                "excerpt": excerpt,
                "published_at": pub,
                "tickers": [],
                "sectors": [],
                "event_type": "general",
            })
            if len(items) >= max_items:
                break

        logger.info("RSS %s: fetched %d items", source_id, len(items))
        return items

    except Exception as exc:
        logger.warning("RSS fetch failed for %s: %s", source_id, exc)
        return []


# ---------------------------------------------------------------------------
# NSE/BSE corporate announcements
# ---------------------------------------------------------------------------

def _fetch_nse_announcements() -> list[dict]:
    """Fetch today's NSE corporate announcements."""
    try:
        import urllib.request
        today = datetime.now(timezone.utc).strftime("%d-%m-%Y")
        url = _NSE_CORP_ACTIONS_URL.format(from_date=today, to_date=today)

        session_headers = {
            "User-Agent": "Mozilla/5.0 (compatible; StoxyBot/1.0)",
            "Referer": "https://www.nseindia.com/",
        }
        # NSE requires a session cookie — first hit the main page
        req_main = urllib.request.Request(
            "https://www.nseindia.com/", headers=session_headers
        )
        opener = urllib.request.build_opener()
        try:
            opener.open(req_main, timeout=10)
        except Exception:
            pass  # Ignore main-page errors; proceed with data fetch

        req = urllib.request.Request(url, headers=session_headers)
        with opener.open(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode())

        items = []
        for ann in raw if isinstance(raw, list) else raw.get("data", []):
            title = ann.get("subject", ann.get("desc", "")).strip()
            symbol = ann.get("symbol", "").upper().strip()
            if not title:
                continue
            items.append({
                "source_id": "nse_announcements",
                "source_url": f"https://www.nseindia.com/companies-listing/corporate-filings-announcements",
                "title": title,
                "excerpt": title[:200],
                "published_at": ann.get("bcast_date", today),
                "tickers": [symbol] if symbol else [],
                "sectors": [],
                "event_type": "general",
            })

        logger.info("NSE announcements: fetched %d items", len(items))
        return items

    except Exception as exc:
        logger.warning("NSE announcements fetch failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def run_daily_poll() -> dict:
    """
    Run the full daily news ingestion pipeline.
    Returns a summary dict: {items_fetched, items_written, items_quarantined, items_skipped_dedup}
    """
    from services.news_pipeline.safety_filter import sanitize
    from services.news_pipeline.entity_extractor import extract_entities

    now = datetime.now(timezone.utc).isoformat()
    all_items: list[dict] = []

    # 1. Fetch all RSS sources
    for feed in _RSS_FEEDS:
        items = _fetch_rss(feed["source_id"], feed["url"], feed["max_items"])
        all_items.extend(items)

    # 2. NSE/BSE announcements → go to filings table
    nse_items = _fetch_nse_announcements()

    # 3. Run entity extraction on news items
    if all_items:
        all_items = extract_entities(all_items)

    # 4. Safety filter + persist
    conn = _get_conn()
    counts = {"items_fetched": len(all_items) + len(nse_items),
              "items_written": 0, "items_quarantined": 0, "items_skipped_dedup": 0}

    try:
        # Process RSS news → news_items table
        for item in all_items:
            sha = _item_sha(item["title"], item.get("tickers", []))

            if _already_exists(conn, sha, "news_items"):
                counts["items_skipped_dedup"] += 1
                continue

            result = sanitize(item["title"], item.get("excerpt", ""))

            if result.rejected:
                counts["items_quarantined"] += 1
                continue

            item["id"] = sha
            item["retrieved_at"] = now
            item["title"] = result.title
            item["excerpt"] = result.excerpt
            item["safety_class"] = result.safety_class

            try:
                _insert_news_item(conn, item)
                conn.commit()
                counts["items_written"] += 1
            except sqlite3.IntegrityError:
                counts["items_skipped_dedup"] += 1
            except Exception as exc:
                logger.warning("Failed to insert news item: %s", exc)

        # Process NSE announcements → filings table
        if nse_items:
            nse_items = extract_entities(nse_items)
        for item in nse_items:
            sha = _item_sha(item["title"], item.get("tickers", []))

            if _already_exists(conn, sha, "filings"):
                counts["items_skipped_dedup"] += 1
                continue

            result = sanitize(item["title"], item.get("excerpt", ""))
            if result.rejected:
                counts["items_quarantined"] += 1
                continue

            item["id"] = sha
            item["retrieved_at"] = now
            item["title"] = result.title
            item["excerpt"] = result.excerpt
            item["safety_class"] = result.safety_class
            # NSE announcements go to filings table
            item["event_type"] = item.get("event_type", "general")

            try:
                _insert_filing(conn, item)
                conn.commit()
                counts["items_written"] += 1
            except sqlite3.IntegrityError:
                counts["items_skipped_dedup"] += 1
            except Exception as exc:
                logger.warning("Failed to insert filing: %s", exc)

        # --- yfinance per-stock news (batch rotate through NSE 500) ---
        try:
            from services.news_pipeline.yfinance_fetcher import (
                fetch_stock_news, fetch_finnhub_general_news, fetch_calendar_filings,
                fetch_company_news,
            )
            symbols: list[str] = []
            if _NSE500_PATH.exists():
                symbols = json.loads(_NSE500_PATH.read_text())

            from datetime import date as _date
            day_of_year = _date.today().timetuple().tm_yday
            start = (day_of_year * _YFINANCE_BATCH_SIZE) % max(len(symbols), 1)
            batch = symbols[start:start + _YFINANCE_BATCH_SIZE]

            for sym in batch:
                for item in fetch_stock_news(sym, since_hours=48):
                    sha = _item_sha(item["title"], item.get("tickers", []))
                    if _already_exists(conn, sha, "news_items"):
                        counts["items_skipped_dedup"] += 1
                        continue
                    item["id"] = sha
                    try:
                        _insert_news_item(conn, item)
                        conn.commit()
                        counts["items_written"] += 1
                    except sqlite3.IntegrityError:
                        counts["items_skipped_dedup"] += 1
                    except Exception as exc:
                        logger.warning("yfinance news insert failed (%s): %s", sym, exc)

            # Finnhub general market news
            for item in fetch_finnhub_general_news(_FINNHUB_API_KEY, limit=80):
                sha = _item_sha(item["title"], item.get("tickers", []))
                if _already_exists(conn, sha, "news_items"):
                    counts["items_skipped_dedup"] += 1
                    continue
                item["id"] = sha
                try:
                    _insert_news_item(conn, item)
                    conn.commit()
                    counts["items_written"] += 1
                except sqlite3.IntegrityError:
                    counts["items_skipped_dedup"] += 1
                except Exception as exc:
                    logger.warning("Finnhub news insert failed: %s", exc)

            # Finnhub per-company news for the watchlist/portfolio universe —
            # single-stock stories that the deterministic tagger tags ~100%.
            for sym in _relevant_symbols(conn):
                for item in fetch_company_news(sym, _FINNHUB_API_KEY, since_days=7):
                    sha = _item_sha(item["title"], item.get("tickers", []))
                    if _already_exists(conn, sha, "news_items"):
                        counts["items_skipped_dedup"] += 1
                        continue
                    item["id"] = sha
                    try:
                        _insert_news_item(conn, item)
                        conn.commit()
                        counts["items_written"] += 1
                    except sqlite3.IntegrityError:
                        counts["items_skipped_dedup"] += 1
                    except Exception as exc:
                        logger.warning("Finnhub company news insert failed (%s): %s", sym, exc)

            # yfinance calendar filings (earnings dates, ex-div)
            for sym in batch:
                for item in fetch_calendar_filings(sym):
                    sha = _item_sha(item["title"], item.get("tickers", []))
                    if _already_exists(conn, sha, "filings"):
                        counts["items_skipped_dedup"] += 1
                        continue
                    item["id"] = sha
                    try:
                        _insert_filing(conn, item)
                        conn.commit()
                        counts["items_written"] += 1
                    except sqlite3.IntegrityError:
                        counts["items_skipped_dedup"] += 1
                    except Exception as exc:
                        logger.warning("Calendar filing insert failed (%s): %s", sym, exc)

        except Exception as exc:
            logger.warning("yfinance/finnhub fetch block failed: %s", exc)

    finally:
        conn.close()

    logger.info("Daily poll complete: %s", counts)
    return counts
