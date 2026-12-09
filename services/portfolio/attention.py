"""
Attention feed — Phase 3.

Builds a prioritized, capped "needs attention" feed for the portfolio home page.
Active sources:
  1. Guardian alerts (severity=high)
  2. Tax actions — ONLY when has_trade_history=True (severity=med)
  3. Holdings-scoped news (severity=low; all users) — capped, deduped per symbol

A fourth "upcoming events" strand is wired but DORMANT (`_EVENTS_ENABLED = False`):
there is no forward-dated calendar data source yet (yfinance `.NS` earnings dates 404;
corp-actions map has no future entries), so it would never fire for any user. We do not
advertise a capability that can't deliver — flip the flag when a source exists (NSE
corporate-events fast-follow). See docs/qa/2026-07-05-portfolio-value-gaps-and-improvements.md §V8.

Each source is wrapped in try/except so one failure does NOT kill the feed.
Public API:
    build_attention(user_id, *, has_trade_history=False) → dict
"""

from __future__ import annotations

import datetime
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

# Module-level imports so tests can patch these names on this module.
# Each is wrapped with a try/except at import time to allow the module
# to load even in environments where optional deps are absent.
try:
    from services.events.builder import get_portfolio_events
except Exception:  # pragma: no cover
    get_portfolio_events = None  # type: ignore[assignment]

try:
    from services.tax.harvest import get_harvest_recommendations
except Exception:  # pragma: no cover
    get_harvest_recommendations = None  # type: ignore[assignment]

from services.portfolio.overview import _DB_PATH

logger = logging.getLogger("stoxy.portfolio.attention")

# ---------------------------------------------------------------------------
# Severity numeric weights for sorting
# ---------------------------------------------------------------------------
_SEV_NUM: dict[str, int] = {"high": 3, "med": 2, "low": 1}

# Per-type caps applied BEFORE the final sort
_CAP_GUARDIAN = 5
_CAP_TAX = 4
_CAP_EVENT = 3
_CAP_NEWS = 3
_CAP_TOTAL = 10

# Events strand: wired but dormant until a forward-dated calendar source exists (V8).
# Kept as a flag (not deleted) so it's a one-line re-enable + the wired path stays tested.
_EVENTS_ENABLED = False


# ---------------------------------------------------------------------------
# Internal: guardian DB query (extracted so tests can patch it cleanly)
# ---------------------------------------------------------------------------

def _query_guardian_events(user_id: str) -> list[dict]:
    """Query guardian_events for unacknowledged alerts. Returns list[dict]."""
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, rule_name, severity, intervention_message, created_at "
            "FROM guardian_events "
            "WHERE user_id=? AND acknowledged=0 "
            "ORDER BY created_at DESC LIMIT 10",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Source mappers
# ---------------------------------------------------------------------------

def _guardian_items(user_id: str) -> list[dict]:
    try:
        rows = _query_guardian_events(user_id)
        items = [
            {
                "type": "guardian",
                "severity": "high",
                "title": r.get("rule_name", "Alert"),
                "detail": r.get("intervention_message", ""),
                "href": "/guardian",
                "as_of": r.get("created_at", ""),
            }
            for r in rows
        ]
        return items[:_CAP_GUARDIAN]
    except Exception as exc:
        logger.warning("guardian_items failed: %s", exc)
        return []


def _event_items(user_id: str) -> list[dict]:
    if not _EVENTS_ENABLED:
        return []  # dormant strand — no forward-dated calendar source yet (V8)
    try:
        fn = get_portfolio_events
        if fn is None:
            return []
        payload = fn(user_id, days=21)
        events = payload.get("events", []) if isinstance(payload, dict) else []
        items = []
        for ev in events:
            symbol = ev.get("symbol", "")
            event_type = ev.get("event_type", "event")
            title = f"{symbol} {event_type}".strip()
            event_date = ev.get("event_date", "")
            days_away = ev.get("days_away")
            detail_parts = []
            if event_date:
                detail_parts.append(event_date)
            if days_away is not None:
                detail_parts.append(f"{days_away}d away")
            detail_inner = ev.get("detail", {})
            if isinstance(detail_inner, dict):
                for k, v in detail_inner.items():
                    if v is not None:
                        detail_parts.append(f"{k}: {v}")
            detail = " | ".join(detail_parts) if detail_parts else event_type
            items.append({
                "type": "event",
                "severity": "low",
                "title": title,
                "detail": detail,
                "href": "/events",
                "as_of": event_date or "",
            })
        return items[:_CAP_EVENT]
    except Exception as exc:
        logger.warning("event_items failed: %s", exc)
        return []


def _tax_items(user_id: str) -> list[dict]:
    try:
        fn = get_harvest_recommendations
        if fn is None:
            return []
        payload = fn(user_id)
        if not isinstance(payload, dict):
            return []

        today = datetime.date.today().isoformat()
        items: list[dict] = []

        # Loss harvest candidates (STCG or LTCG losses worth noting)
        for candidate in payload.get("loss_harvest_candidates", []):
            symbol = candidate.get("symbol", "")
            unrealised_pnl = candidate.get("unrealised_pnl", 0)
            # Format as a plain amount without BUY/SELL/HOLD language
            amount_str = f"₹{abs(unrealised_pnl):,.0f} unrealised loss"
            items.append({
                "type": "tax",
                "severity": "med",
                "title": "Harvestable loss",
                "detail": f"{symbol}: {amount_str}",
                "href": "/tax",
                "as_of": today,
            })

        # Near-deadline wait candidates (soonest first — already sorted by harvest.py)
        for candidate in payload.get("wait_candidates", []):
            symbol = candidate.get("symbol", "")
            days_to_ltcg = candidate.get("days_to_ltcg")
            if days_to_ltcg is None:
                continue
            items.append({
                "type": "tax",
                "severity": "med",
                "title": "Near LTCG deadline",
                "detail": f"{symbol}: {days_to_ltcg}d to LTCG eligibility",
                "href": "/tax",
                "as_of": today,
            })

        return items[:_CAP_TAX]
    except Exception as exc:
        logger.warning("tax_items failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# News source — holdings-scoped (broker-free; reads snapshot + news_items)
# ---------------------------------------------------------------------------

def _holdings_symbols(user_id: str) -> list[str]:
    """Distinct symbols from the user's LATEST holdings snapshot (broker-free —
    never a live Kite call). Mirrors sync._read_latest_snapshot's MAX(snapshot_at)."""
    conn = sqlite3.connect(str(_DB_PATH))
    try:
        row = conn.execute(
            "SELECT MAX(snapshot_at) AS latest FROM user_holdings_snapshot WHERE user_id=?",
            (user_id,),
        ).fetchone()
        latest = row[0] if row else None
        if not latest:
            return []
        rows = conn.execute(
            "SELECT DISTINCT symbol FROM user_holdings_snapshot WHERE user_id=? AND snapshot_at=?",
            (user_id, latest),
        ).fetchall()
        return [str(r[0]).upper() for r in rows if r[0]]
    finally:
        conn.close()


def _query_holdings_news(limit_scan: int = 100) -> list[dict]:
    """Most-recent safety-filtered news_items (projection). Newest first.
    Same safety gate as the Daily Brief (clean/suspicious only)."""
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT title, excerpt, source_url, published_at, tickers "
            "FROM news_items "
            "WHERE safety_class IN ('clean', 'suspicious') "
            "ORDER BY published_at DESC LIMIT ?",
            (limit_scan,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _parse_tickers(raw: Any) -> list[str]:
    try:
        return [str(t).upper() for t in json.loads(raw or "[]")]
    except Exception:
        return []


def _news_items(user_id: str) -> list[dict]:
    """Holdings-scoped news, deduped by symbol, capped at _CAP_NEWS, severity=low.

    News ranks BELOW guardian/tax so deadlines are never buried. Each item deep-links
    to the symbol page (where the full headline set is already rendered). The headline
    is surfaced as source data — a factual quote, not platform advice.
    """
    try:
        held = {s.upper() for s in _holdings_symbols(user_id)}
        if not held:
            return []
        items: list[dict] = []
        seen: set[str] = set()
        for r in _query_holdings_news():
            match = next((t for t in _parse_tickers(r.get("tickers")) if t in held), None)
            if match is None or match in seen:
                continue
            seen.add(match)
            items.append({
                "type": "news",
                "severity": "low",
                "title": f"{match} in the news",
                "detail": r.get("title", "") or "",
                "href": f"/portfolio/{match}",
                "as_of": r.get("published_at", "") or "",
            })
            if len(items) >= _CAP_NEWS:
                break
        return items
    except Exception as exc:
        logger.warning("news_items failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_attention(user_id: str, *, has_trade_history: bool = False) -> dict[str, Any]:
    """
    Prioritized, capped 'needs attention' feed.

    Returns:
        {
            "items": [ {type, severity, title, detail, href, as_of} ],
            "as_of": <utc iso timestamp>,
        }

    Each source is wrapped so a single failure does NOT kill the whole feed.
    """
    as_of = datetime.datetime.utcnow().isoformat()

    items: list[dict] = []

    # Source 1: Guardian alerts
    items.extend(_guardian_items(user_id))

    # Source 2: Upcoming portfolio events (dormant unless _EVENTS_ENABLED — see module docstring)
    items.extend(_event_items(user_id))

    # Source 3: Tax actions — Axis-B gate
    if has_trade_history:
        items.extend(_tax_items(user_id))

    # Source 4: Holdings-scoped news (all users; severity=low ranks below guardian/tax)
    items.extend(_news_items(user_id))

    # Sort by (severity_num desc, as_of desc), cap at _CAP_TOTAL
    # Two-pass stable sort: secondary key first, primary key second.
    # Pass 1: sort by as_of descending (later timestamps first)
    items.sort(key=lambda it: it.get("as_of") or "", reverse=True)
    # Pass 2: stable sort by severity descending (high > med > low)
    items.sort(key=lambda it: _SEV_NUM.get(it.get("severity", "low"), 1), reverse=True)
    items = items[:_CAP_TOTAL]

    return {"items": items, "as_of": as_of}
