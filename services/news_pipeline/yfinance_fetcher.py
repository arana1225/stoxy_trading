"""
yfinance-based news and calendar event fetcher for the news ingestion pipeline.

Public API:
    fetch_stock_news(symbol, since_hours) -> list[dict]
    fetch_finnhub_general_news(api_key, limit) -> list[dict]
    fetch_calendar_filings(symbol) -> list[dict]
"""
from __future__ import annotations
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

logger = logging.getLogger("stoxy.news_pipeline.yfinance_fetcher")

# Suppress yfinance's non-actionable 404/delisted noise in ANY process that fetches
# through this module — including the news cron / ingestion pipeline, which configure
# logging via logging.basicConfig and never call setup_logging(). Idempotent.
try:
    from core.logging_utils import install_yfinance_log_filter
    install_yfinance_log_filter()
except Exception:  # never let logging setup break the fetcher
    pass


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_pub_date(raw: str) -> str:
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%a, %d %b %Y %H:%M:%S %z"):
        try:
            dt = datetime.strptime(raw, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    return raw


def fetch_stock_news(symbol: str, since_hours: int = 48) -> list[dict]:
    """Fetch recent news for a single NSE symbol via yfinance."""
    try:
        import yfinance as yf
        cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)
        ticker = yf.Ticker(f"{symbol}.NS")
        raw_news = ticker.news or []
        items = []
        for article in raw_news:
            content = article.get("content") or {}
            if not isinstance(content, dict):
                continue
            title = (content.get("title") or "").strip()
            if not title:
                continue
            summary = (content.get("summary") or content.get("description") or "").strip()
            pub_raw = content.get("pubDate") or ""
            pub_iso = _parse_pub_date(pub_raw) if pub_raw else _utc_now_iso()
            try:
                pub_dt = datetime.fromisoformat(pub_iso.replace("Z", "+00:00"))
                if pub_dt < cutoff:
                    continue
            except Exception:
                pass
            url = ""
            canonical = content.get("canonicalUrl") or {}
            if isinstance(canonical, dict):
                url = canonical.get("url") or ""
            provider = content.get("provider") or {}
            provider_name = provider.get("displayName") or "yfinance" if isinstance(provider, dict) else "yfinance"
            items.append({
                "source_id": "yfinance_news",
                "source_url": url,
                "published_at": pub_iso,
                "retrieved_at": _utc_now_iso(),
                "title": title,
                "excerpt": summary[:500],
                "tickers": [symbol.upper()],
                "sectors": [],
                "event_type": "general",
                "safety_class": "clean",
            })
        logger.debug("fetch_stock_news %s: %d items", symbol, len(items))
        return items
    except Exception as exc:
        logger.warning("fetch_stock_news failed for %s: %s", symbol, exc)
        return []


def fetch_finnhub_general_news(api_key: str, limit: int = 100) -> list[dict]:
    """Fetch general market news from Finnhub (market-wide, not stock-specific)."""
    if not api_key:
        return []
    try:
        import requests
        r = requests.get(
            "https://finnhub.io/api/v1/news",
            params={"category": "general", "token": api_key},
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list):
            return []
        items = []
        for article in data[:limit]:
            title = (article.get("headline") or "").strip()
            if not title:
                continue
            ts = article.get("datetime", 0)
            try:
                pub_iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            except Exception:
                pub_iso = _utc_now_iso()
            items.append({
                "source_id": "finnhub_general",
                "source_url": article.get("url") or "",
                "published_at": pub_iso,
                "retrieved_at": _utc_now_iso(),
                "title": title,
                "excerpt": (article.get("summary") or "")[:500],
                "tickers": [],
                "sectors": [],
                "event_type": "economy",
                "safety_class": "clean",
            })
        logger.debug("fetch_finnhub_general_news: %d items", len(items))
        return items
    except Exception as exc:
        logger.warning("fetch_finnhub_general_news failed: %s", exc)
        return []


def fetch_company_news(symbol: str, api_key: str, since_days: int = 7) -> list[dict]:
    """Fetch single-stock news for one NSE symbol from Finnhub's company-news API.

    Market-level RSS feeds carry mostly macro stories; this endpoint supplies
    stock-specific articles for the symbols users follow, raising the taggable
    supply (Part 1 Fix 2). Tagged to `symbol` at the source. Degrades to [] on no
    key / no data / any error so the poller never breaks on it.
    """
    if not api_key:
        return []
    try:
        import requests
        today = datetime.now(timezone.utc).date()
        frm = (today - timedelta(days=max(1, since_days))).isoformat()
        r = requests.get(
            "https://finnhub.io/api/v1/company-news",
            params={"symbol": f"{symbol.upper()}.NS", "from": frm,
                    "to": today.isoformat(), "token": api_key},
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list):
            return []
        items = []
        for article in data:
            title = (article.get("headline") or "").strip()
            if not title:
                continue
            ts = article.get("datetime", 0)
            try:
                pub_iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            except Exception:
                pub_iso = _utc_now_iso()
            items.append({
                "source_id": "finnhub_company",
                "source_url": article.get("url") or "",
                "published_at": pub_iso,
                "retrieved_at": _utc_now_iso(),
                "title": title,
                "excerpt": (article.get("summary") or "")[:500],
                "tickers": [symbol.upper()],
                "sectors": [],
                "event_type": "general",
                "safety_class": "clean",
            })
        logger.debug("fetch_company_news %s: %d items", symbol, len(items))
        return items
    except Exception as exc:
        logger.warning("fetch_company_news failed for %s: %s", symbol, exc)
        return []


def fetch_calendar_filings(symbol: str) -> list[dict]:
    """
    Convert yfinance calendar events (earnings dates, ex-div dates) into
    filing-shaped dicts for insertion into the filings FTS5 table.
    """
    try:
        import yfinance as yf
        import datetime as _dt
        ticker = yf.Ticker(f"{symbol}.NS")
        cal = ticker.calendar
        if not cal or not isinstance(cal, dict):
            return []
        items = []
        now_iso = _utc_now_iso()

        def _date_iso(d) -> str:
            if isinstance(d, _dt.date):
                return d.isoformat()
            return str(d)

        ex_div = cal.get("Ex-Dividend Date")
        if ex_div:
            items.append({
                "source_id": "yfinance_calendar",
                "source_url": "",
                "published_at": _date_iso(ex_div),
                "retrieved_at": now_iso,
                "title": f"{symbol} Ex-Dividend Date: {_date_iso(ex_div)}",
                "excerpt": (
                    f"{symbol} shares trade ex-dividend on {_date_iso(ex_div)}. "
                    "Investors must own shares before this date to receive the dividend."
                ),
                "tickers": [symbol.upper()],
                "event_type": "dividend",
                "safety_class": "clean",
            })

        earnings_dates = cal.get("Earnings Date") or []
        if isinstance(earnings_dates, list):
            for ed in earnings_dates[:2]:
                rev_avg = cal.get("Revenue Average")
                rev_str = f", Revenue estimate ₹{rev_avg:,.0f}" if rev_avg else ""
                items.append({
                    "source_id": "yfinance_calendar",
                    "source_url": "",
                    "published_at": _date_iso(ed),
                    "retrieved_at": now_iso,
                    "title": f"{symbol} Earnings Date: {_date_iso(ed)}",
                    "excerpt": (
                        f"{symbol} is expected to report quarterly earnings on {_date_iso(ed)}"
                        f"{rev_str}."
                    ),
                    "tickers": [symbol.upper()],
                    "event_type": "earnings",
                    "safety_class": "clean",
                })
        logger.debug("fetch_calendar_filings %s: %d items", symbol, len(items))
        return items
    except Exception as exc:
        logger.warning("fetch_calendar_filings failed for %s: %s", symbol, exc)
        return []
