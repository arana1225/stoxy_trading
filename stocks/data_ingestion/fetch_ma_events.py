"""
M&A / Structural Corporate Events Fetcher
------------------------------------------
Fetches mergers, amalgamations, demergers, and restructuring events
for NSE stocks. These are NOT covered by yfinance or NSE dividend/split feeds.

Sources (in priority order):
  1. manual_corporate_events.yaml — curated override file, authoritative for
     known events that APIs miss (e.g. HDFC-HDFCBANK merger July 2023).
  2. NSE corporate filings API — scheme_of_arrangement, amalgamation, merger
     announcement categories (best-effort; NSE API is unreliable).
  3. yfinance `get_news()` — keyword scan for merger/amalgamation/demerger
     in headlines; date-stamped but noisy.

Output: stocks/outputs/corporate_actions/ma_events.parquet
Schema:
  ticker          str     NSE symbol
  date            date    effective date of the event (not announcement date)
  event_type      str     "merger" | "demerger" | "amalgamation" | "restructuring" | "acquisition"
  counterparty    str     the other entity involved (e.g. "HDFC Ltd")
  is_acquirer     bool    True if this ticker is the surviving/acquiring entity
  source          str     "manual" | "nse_api" | "yfinance_news"
  notes           str     free-text description

Usage
-----
    python -m stocks.data_ingestion.fetch_ma_events
    # or
    from stocks.data_ingestion.fetch_ma_events import batch_fetch_ma_events
    batch_fetch_ma_events(cfg)
"""

import os
import re
from pathlib import Path
from typing import Optional

import pandas as pd
import yaml

from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging

logger = setup_logging("stocks.fetch_ma_events")

_OUTPUT_FILENAME = "ma_events.parquet"
_MANUAL_EVENTS_PATH = Path(__file__).resolve().parents[2] / "stocks" / "config" / "manual_corporate_events.yaml"

_MA_KEYWORDS = re.compile(
    r"\b(merger|amalgamat|demerger|acqui|scheme\s+of\s+arrangement|restructur|absorb|consolidat)\b",
    re.IGNORECASE,
)

_OUTPUT_COLUMNS = [
    "ticker",
    "date",
    "event_type",
    "counterparty",
    "is_acquirer",
    "source",
    "notes",
]


# ─────────────────────────────────────────────────────────────────────────────
# Source 1: Manual override YAML
# ─────────────────────────────────────────────────────────────────────────────

def _load_manual_events(tickers: list[str]) -> list[dict]:
    """
    Load curated M&A events from manual_corporate_events.yaml.
    This is the authoritative source for events that APIs miss.
    """
    if not _MANUAL_EVENTS_PATH.exists():
        logger.warning("[MA] manual_corporate_events.yaml not found at %s", _MANUAL_EVENTS_PATH)
        return []

    try:
        with open(_MANUAL_EVENTS_PATH) as f:
            raw = yaml.safe_load(f) or {}
    except Exception as exc:
        logger.error("[MA] Failed to parse manual_corporate_events.yaml: %s", exc)
        return []

    events = raw.get("ma_events", []) or []
    ticker_set = set(tickers)
    rows = []
    for ev in events:
        ticker = str(ev.get("ticker", "")).strip().upper()
        if ticker not in ticker_set:
            continue
        try:
            date = pd.Timestamp(str(ev["date"])).normalize()
        except Exception:
            logger.warning("[MA] Manual event for %s has invalid date: %s", ticker, ev.get("date"))
            continue
        rows.append({
            "ticker":       ticker,
            "date":         date,
            "event_type":   str(ev.get("event_type", "merger")).lower(),
            "counterparty": str(ev.get("counterparty", "")),
            "is_acquirer":  bool(ev.get("is_acquirer", False)),
            "source":       "manual",
            "notes":        str(ev.get("notes", "")),
        })

    logger.info("[MA] Loaded %d manual M&A events for %d tickers in universe",
                len(rows), len({r["ticker"] for r in rows}))
    return rows


# ─────────────────────────────────────────────────────────────────────────────
# Source 2: NSE corporate filings API (best-effort)
# ─────────────────────────────────────────────────────────────────────────────

_NSE_FILINGS_URL = "https://www.nseindia.com/api/corporates-corporateActions"
_NSE_MA_CATEGORIES = {
    "amalgamation", "merger", "scheme of arrangement",
    "demerger", "acquisition", "restructuring",
}
_NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-actions",
}


def _fetch_nse_ma_events(tickers: list[str]) -> list[dict]:
    """
    Query NSE corporate filings for M&A-category events.
    Returns empty list on any failure — this source is unreliable.
    """
    try:
        import requests
        session = requests.Session()
        # Cookie handshake
        session.get("https://www.nseindia.com", headers=_NSE_HEADERS, timeout=10)
        resp = session.get(
            _NSE_FILINGS_URL,
            headers=_NSE_HEADERS,
            params={"index": "equities"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.info("[MA] NSE filings API unavailable: %s", exc)
        return []

    ticker_set = set(tickers)
    rows = []
    items = data if isinstance(data, list) else data.get("data", [])
    for item in items:
        symbol = str(item.get("symbol", "")).strip().upper()
        if symbol not in ticker_set:
            continue
        category = str(item.get("subject", "") or item.get("category", "")).lower()
        if not any(cat in category for cat in _NSE_MA_CATEGORIES):
            continue
        try:
            date = pd.Timestamp(str(item.get("exDate") or item.get("recDate") or item.get("date", ""))).normalize()
            if pd.isna(date):
                continue
        except Exception:
            continue

        rows.append({
            "ticker":       symbol,
            "date":         date,
            "event_type":   _classify_event_type(category),
            "counterparty": "",
            "is_acquirer":  False,
            "source":       "nse_api",
            "notes":        category[:200],
        })

    logger.info("[MA] NSE filings API returned %d M&A events", len(rows))
    return rows


# ─────────────────────────────────────────────────────────────────────────────
# Source 3: yfinance news keyword scan
# ─────────────────────────────────────────────────────────────────────────────

def _fetch_yfinance_ma_news(tickers: list[str]) -> list[dict]:
    """
    Scan yfinance news headlines for M&A keywords.
    Noisy — only use as a discovery signal, not as ground truth dates.
    Manual override always wins over this source.
    """
    try:
        import yfinance as yf
    except ImportError:
        return []

    rows = []
    for ticker in tickers:
        try:
            yt = yf.Ticker(f"{ticker}.NS")
            news = yt.news or []
        except Exception:
            continue

        for article in news:
            title = str(article.get("title", ""))
            summary = str(article.get("summary", ""))
            text = f"{title} {summary}"
            if not _MA_KEYWORDS.search(text):
                continue
            try:
                pub_ts = article.get("providerPublishTime") or article.get("published", 0)
                date = pd.Timestamp(int(pub_ts), unit="s").normalize()
            except Exception:
                continue

            rows.append({
                "ticker":       ticker,
                "date":         date,
                "event_type":   _classify_event_type(text),
                "counterparty": "",
                "is_acquirer":  False,
                "source":       "yfinance_news",
                "notes":        title[:200],
            })

    logger.info("[MA] yfinance news scan returned %d M&A-keyword hits", len(rows))
    return rows


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _classify_event_type(text: str) -> str:
    t = text.lower()
    if "demerger" in t:
        return "demerger"
    if "amalgamat" in t:
        return "amalgamation"
    if "acqui" in t:
        return "acquisition"
    if "restructur" in t:
        return "restructuring"
    return "merger"


def _merge_and_dedup(all_rows: list[dict]) -> pd.DataFrame:
    """
    Merge events from all sources. Priority: manual > nse_api > yfinance_news.
    Deduplicate on (ticker, date) keeping highest-priority source.
    """
    if not all_rows:
        return pd.DataFrame(columns=_OUTPUT_COLUMNS)

    source_priority = {"manual": 0, "nse_api": 1, "yfinance_news": 2}
    df = pd.DataFrame(all_rows)
    df["_priority"] = df["source"].map(source_priority).fillna(99)
    df = df.sort_values(["ticker", "date", "_priority"])
    # Keep first occurrence per (ticker, date) = highest priority
    df = df.drop_duplicates(subset=["ticker", "date"], keep="first")
    df = df.drop(columns=["_priority"])
    df = df.sort_values(["ticker", "date"]).reset_index(drop=True)
    return df.reindex(columns=_OUTPUT_COLUMNS)


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def fetch_ma_events(tickers: list[str]) -> pd.DataFrame:
    """
    Fetch M&A events for a list of NSE tickers from all sources.
    Returns a DataFrame with schema defined in _OUTPUT_COLUMNS.
    """
    all_rows: list[dict] = []

    # Source 1: manual overrides — always run first, authoritative
    all_rows.extend(_load_manual_events(tickers))

    # Source 2: NSE filings API — best-effort
    all_rows.extend(_fetch_nse_ma_events(tickers))

    # Source 3: yfinance news — discovery only; deduplicated out if manual covers it
    all_rows.extend(_fetch_yfinance_ma_news(tickers))

    df = _merge_and_dedup(all_rows)
    logger.info("[MA] Total M&A events after dedup: %d across %d tickers",
                len(df), df["ticker"].nunique() if not df.empty else 0)
    return df


def audit_universe_coverage(tickers: list[str]) -> None:
    """
    Check which tickers in the universe have NO entry in manual_corporate_events.yaml.
    Logs a WARNING for each — these need manual review before the next training run.

    This is the enforcement mechanism: every time fetch_ma_events runs, it reminds
    the operator which tickers have never been audited for M&A events.
    An absent entry doesn't mean no events exist — it means no one has checked yet.
    """
    if not _MANUAL_EVENTS_PATH.exists():
        logger.warning("[MA-AUDIT] manual_corporate_events.yaml missing — cannot audit universe coverage")
        return

    try:
        with open(_MANUAL_EVENTS_PATH) as f:
            raw = yaml.safe_load(f) or {}
    except Exception as exc:
        logger.warning("[MA-AUDIT] Cannot parse manual YAML for audit: %s", exc)
        return

    events = raw.get("ma_events", []) or []
    audited_tickers = {str(ev.get("ticker", "")).strip().upper() for ev in events}
    universe_set = set(tickers)

    unaudited = sorted(universe_set - audited_tickers)
    if unaudited:
        logger.warning(
            "[MA-AUDIT] %d tickers in universe have NO entry in manual_corporate_events.yaml "
            "and have never been audited for M&A events: %s\n"
            "  → Review each ticker and add an entry (even a placeholder 'no M&A' note).\n"
            "  → File: stocks/config/manual_corporate_events.yaml",
            len(unaudited), ", ".join(unaudited)
        )
    else:
        logger.info("[MA-AUDIT] All %d universe tickers have manual M&A audit entries. ✓", len(tickers))


def batch_fetch_ma_events(cfg: Optional[dict] = None) -> pd.DataFrame:
    """
    Fetch M&A events for all underlyings in config and write to
    stocks/outputs/corporate_actions/ma_events.parquet.
    Appends new events, deduplicates, preserves history.

    Also audits universe coverage — logs a WARNING for any ticker that has
    never been reviewed in manual_corporate_events.yaml. This enforces the
    practice of manually checking every stock for M&A events before training.
    """
    cfg = cfg or load_stocks_config()
    tickers = get_universe(cfg)
    out_dir = os.path.join(cfg["output_dir"], "corporate_actions")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, _OUTPUT_FILENAME)

    # Audit: warn about any tickers not yet reviewed in the manual YAML
    audit_universe_coverage(tickers)

    fresh = fetch_ma_events(tickers)

    # Merge with existing parquet so we don't lose historical manual entries
    if os.path.exists(out_path):
        try:
            existing = pd.read_parquet(out_path)
            existing["date"] = pd.to_datetime(existing["date"], errors="coerce")
            combined = pd.concat([existing, fresh], ignore_index=True)
            # Re-dedup: manual > nse_api > yfinance_news
            source_priority = {"manual": 0, "nse_api": 1, "yfinance_news": 2}
            combined["_priority"] = combined["source"].map(source_priority).fillna(99)
            combined = combined.sort_values(["ticker", "date", "_priority"])
            combined = combined.drop_duplicates(subset=["ticker", "date"], keep="first")
            combined = combined.drop(columns=["_priority"])
            fresh = combined.sort_values(["ticker", "date"]).reset_index(drop=True)
        except Exception as exc:
            logger.warning("[MA] Could not merge with existing parquet: %s — overwriting", exc)

    fresh.to_parquet(out_path, index=False)
    logger.info("[MA] Saved %d M&A events → %s", len(fresh), out_path)
    return fresh


if __name__ == "__main__":
    result = batch_fetch_ma_events()
    print(result.to_string() if not result.empty else "No M&A events found.")
