"""
Portfolio Event Calendar Builder — P2.5

Builds a 21-day event window scoped to the user's live holdings.
Sources:
  1. Earnings calendar (services.digest.earnings_calendar)
  2. Corporate actions (feature parquet corp_action_flag)
  3. Insider filings (feature parquet insider_* columns)
  4. Dividends (corp actions basis map)

Persists events to portfolio_events table and returns them.
Alert push at T-2 days is handled by alert_rules wired to guardian push infra.

Public API:
    get_portfolio_events(user_id, days=21) → dict
    refresh_portfolio_events(user_id, days=21) → dict
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("stoxy.events.builder")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------

def _db_conn() -> sqlite3.Connection:
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3  # type: ignore[import]
            conn = sqlcipher3.connect(str(_DB_PATH))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(_DB_PATH))
    except ImportError:
        conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# Holdings helper
# ---------------------------------------------------------------------------

def _get_holdings(user_id: str) -> List[Dict[str, Any]]:
    try:
        from services.portfolio.sync import get_holdings_for_user
        rows, _, _ = get_holdings_for_user(user_id)
        return rows or []
    except Exception as exc:
        logger.debug("get_holdings for events failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Event collectors
# ---------------------------------------------------------------------------

_EARNINGS_TIMEOUT = 4.0  # per-call wall-clock cap; degrade to [] rather than stall


def _collect_earnings_events(symbols: List[str], days: int) -> List[Dict[str, Any]]:
    if not symbols:
        return []
    try:
        from services.digest.earnings_calendar import get_earnings_calendar
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(get_earnings_calendar, symbols, days)
        # get_earnings_calendar now parallelises internally; cap wall-clock time
        cal = future.result(timeout=_EARNINGS_TIMEOUT)
        # cal is a List[dict] — iterate directly
        events: List[Dict[str, Any]] = []
        for item in (cal if isinstance(cal, list) else []):
            if item.get("date") is None:
                continue  # skip unavailable stubs — no date = not a real upcoming event
            events.append({
                "symbol": item.get("symbol", ""),
                "event_type": "earnings",
                "event_date": item.get("date"),
                "days_away": (
                    (date.fromisoformat(item["date"]) - date.today()).days
                    if item.get("date") else None
                ),
                "detail": item.get("historical_stats", {}),
            })
        return events
    except Exception as exc:
        logger.debug("earnings events collection failed: %s", exc)
        return []


def _collect_corp_action_events(symbols: List[str], days: int) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    today = date.today()
    cutoff = today + timedelta(days=days)
    try:
        import pandas as pd
        for sym in symbols:
            path = _REPO_ROOT / "stocks" / "outputs" / "features" / f"{sym}_features.parquet"
            if not path.exists():
                continue
            try:
                df = pd.read_parquet(path)
                if "corp_action_flag" not in df.columns or "date" not in df.columns:
                    continue
                df["_date"] = pd.to_datetime(df["date"]).dt.date
                future = df[(df["_date"] > today) & (df["_date"] <= cutoff) & (df["corp_action_flag"] != 0)]
                for _, row in future.iterrows():
                    ev_date = str(row["_date"])
                    events.append({
                        "symbol": sym,
                        "event_type": "corp_action",
                        "event_date": ev_date,
                        "days_away": (row["_date"] - today).days,
                        "detail": {
                            "corp_action_flag": int(row.get("corp_action_flag", 0)),
                            "basis_note": str(row.get("basis_note", "")) if "basis_note" in df.columns else None,
                        },
                    })
            except Exception:
                continue
    except Exception as exc:
        logger.debug("corp action events collection failed: %s", exc)
    return events


def _collect_insider_events(symbols: List[str], days: int) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    today = date.today()
    cutoff = today + timedelta(days=days)
    try:
        import pandas as pd
        for sym in symbols:
            path = _REPO_ROOT / "stocks" / "outputs" / "features" / f"{sym}_features.parquet"
            if not path.exists():
                continue
            try:
                df = pd.read_parquet(path)
                insider_cols = [c for c in df.columns if c.startswith("insider_")]
                if not insider_cols or "date" not in df.columns:
                    continue
                df["_date"] = pd.to_datetime(df["date"]).dt.date
                # Look for rows where insider net buys/sells spike
                if "insider_net_shares" in df.columns:
                    recent = df[(df["_date"] > today - timedelta(days=7)) & (df["_date"] <= cutoff)]
                    for _, row in recent.iterrows():
                        net = float(row.get("insider_net_shares", 0) or 0)
                        if abs(net) > 1000:  # meaningful insider move
                            events.append({
                                "symbol": sym,
                                "event_type": "insider",
                                "event_date": str(row["_date"]),
                                "days_away": (row["_date"] - today).days,
                                "detail": {
                                    "insider_net_shares": round(net, 0),
                                    "direction": "buy" if net > 0 else "sell",
                                },
                            })
            except Exception:
                continue
    except Exception as exc:
        logger.debug("insider events collection failed: %s", exc)
    return events


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist_events(user_id: str, events: List[Dict[str, Any]]) -> None:
    """Upsert all events for this user (replace stale data for the symbols)."""
    if not events:
        return
    now = datetime.now(timezone.utc).isoformat()
    symbols = list({e["symbol"] for e in events})
    conn = _db_conn()
    try:
        # Clear stale events for these symbols
        placeholders = ",".join("?" * len(symbols))
        conn.execute(
            f"DELETE FROM portfolio_events WHERE user_id=? AND symbol IN ({placeholders})",
            [user_id] + symbols,
        )
        for ev in events:
            conn.execute(
                """
                INSERT INTO portfolio_events
                  (id, user_id, symbol, event_type, event_date, event_detail, days_away, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    ev["symbol"],
                    ev["event_type"],
                    ev.get("event_date"),
                    json.dumps(ev.get("detail", {})),
                    ev.get("days_away"),
                    now,
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _load_events(user_id: str, days: int) -> List[Dict[str, Any]]:
    today = date.today()
    cutoff = str(today + timedelta(days=days))
    conn = _db_conn()
    try:
        rows = conn.execute(
            """
            SELECT id, symbol, event_type, event_date, event_detail, days_away, push_sent
            FROM portfolio_events
            WHERE user_id=? AND (event_date IS NULL OR event_date <= ?)
            ORDER BY event_date ASC
            """,
            (user_id, cutoff),
        ).fetchall()
    finally:
        conn.close()

    result = []
    for r in rows:
        detail = {}
        try:
            detail = json.loads(r["event_detail"] or "{}")
        except Exception:
            pass
        result.append({
            "id": r["id"],
            "symbol": r["symbol"],
            "event_type": r["event_type"],
            "event_date": r["event_date"],
            "days_away": r["days_away"],
            "detail": detail,
            "push_sent": bool(r["push_sent"]),
        })
    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def refresh_portfolio_events(user_id: str, days: int = 21) -> Dict[str, Any]:
    """Re-collect and persist events for user's holdings."""
    holdings = _get_holdings(user_id)
    symbols = [h.get("symbol", "") for h in holdings if h.get("symbol")]

    events: List[Dict[str, Any]] = []
    events.extend(_collect_earnings_events(symbols, days))
    events.extend(_collect_corp_action_events(symbols, days))
    events.extend(_collect_insider_events(symbols, days))

    # Deduplicate: keep first seen per (symbol, event_type, event_date)
    seen: set = set()
    deduped: List[Dict[str, Any]] = []
    for ev in events:
        key = (ev["symbol"], ev["event_type"], ev.get("event_date", ""))
        if key not in seen:
            seen.add(key)
            deduped.append(ev)

    _persist_events(user_id, deduped)
    return _format_response(user_id, deduped, symbols, days)


def get_portfolio_events(user_id: str, days: int = 21) -> Dict[str, Any]:
    """Return cached events (re-fetching if stale or empty)."""
    holdings = _get_holdings(user_id)
    symbols = [h.get("symbol", "") for h in holdings if h.get("symbol")]

    cached = _load_events(user_id, days)
    if cached:
        return _format_response(user_id, cached, symbols, days)

    return refresh_portfolio_events(user_id, days)


def _format_response(
    user_id: str,
    events: List[Dict[str, Any]],
    symbols: List[str],
    days: int,
) -> Dict[str, Any]:
    earnings = [e for e in events if e["event_type"] == "earnings"]
    corp = [e for e in events if e["event_type"] == "corp_action"]
    insider = [e for e in events if e["event_type"] == "insider"]

    return {
        "user_id": user_id,
        "window_days": days,
        "holdings_symbols": symbols,
        "event_count": len(events),
        "events": events,
        "by_type": {
            "earnings": earnings,
            "corp_action": corp,
            "insider": insider,
        },
        "disclaimer": (
            "Event dates are estimates from third-party sources. "
            "Verify upcoming events with official company/exchange filings."
        ),
    }
