"""
Stoxy Watchlist & Alerts API
------------------------------
POST   /watchlist                    — add symbol to watchlist
DELETE /watchlist/{symbol}           — remove symbol
GET    /watchlist                    — get user's watchlist
GET    /watchlist/digests            — digests for all watchlist symbols

POST   /alerts/rules                 — create alert rule
GET    /alerts/rules                 — list alert rules
DELETE /alerts/rules/{rule_id}       — delete alert rule
GET    /alerts/history               — recent fired alerts (last 50)
POST   /alerts/history/{alert_id}/ack — acknowledge alert

user_id is always derived from the verified JWT (request.state.user.id), never the path.
"""

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from services.auth.deps import UserClaims, get_current_user

DB_PATH = Path("storage/stoxy.db")

router = APIRouter(tags=["watchlist"])

_SECTOR_CONCENTRATION_THRESHOLD = 30.0   # % of watchlist in one sector → warning


def _build_sector_breakdown(symbols: List[str]) -> Dict[str, Any]:
    if not symbols:
        return {"sector_breakdown": [], "concentration_warnings": []}

    try:
        from core.sector_taxonomy import get_sector
    except Exception:
        return {"sector_breakdown": [], "concentration_warnings": []}

    sector_syms: Dict[str, List[str]] = {}
    for sym in symbols:
        sector = get_sector(sym) or "Unknown"
        sector_syms.setdefault(sector, []).append(sym)

    total = len(symbols)
    breakdown = sorted(
        [
            {
                "sector": sec,
                "symbols": syms,
                "symbol_count": len(syms),
                "pct_of_watchlist": round(len(syms) / total * 100, 1),
            }
            for sec, syms in sector_syms.items()
        ],
        key=lambda x: -x["symbol_count"],
    )

    warnings: List[str] = []
    for entry in breakdown:
        pct = entry["pct_of_watchlist"]
        if pct >= _SECTOR_CONCENTRATION_THRESHOLD:
            n = entry["symbol_count"]
            warnings.append(
                f"Your watchlist is {pct:.0f}% {entry['sector']} ({n}/{total} symbols) "
                f"— these tend to move together during sector-wide events."
            )

    return {"sector_breakdown": breakdown, "concentration_warnings": warnings}


FREE_TIER_LIMIT = 5
PRO_TIER_LIMIT = 20
PRO_PLUS_TIER_LIMIT = 100_000  # effectively unlimited (Pro+ / beta-open)


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class WatchlistAddRequest(BaseModel):
    symbol: str
    notes: Optional[str] = None
    tier: str = "free"   # "free" | "pro"


class AlertRuleRequest(BaseModel):
    symbol: str
    alert_type: str   # price_spike | volume_spike | sentiment_shift | regime_change | earnings_near
    threshold: Optional[float] = None


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS user_watchlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            added_at TEXT NOT NULL DEFAULT (datetime('now')),
            notes TEXT,
            UNIQUE(user_id, symbol)
        );
        CREATE TABLE IF NOT EXISTS alert_rule (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            alert_type TEXT NOT NULL,
            threshold REAL,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS alert_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            alert_type TEXT NOT NULL,
            message TEXT NOT NULL,
            value REAL,
            fired_at TEXT NOT NULL DEFAULT (datetime('now')),
            acknowledged INTEGER NOT NULL DEFAULT 0
        );
    """)
    conn.commit()


# ---------------------------------------------------------------------------
# Watchlist endpoints
# ---------------------------------------------------------------------------

@router.post("/watchlist")
def add_to_watchlist(
    req: WatchlistAddRequest,
    user: UserClaims = Depends(get_current_user),
):
    user_id = user.id
    symbol = req.symbol.strip().upper()
    # pro+ (and beta-open, which resolves everyone to pro+) is effectively unlimited;
    # the old `=="pro" else FREE` gave pro+ users the free cap of 5.
    limit = {"free": FREE_TIER_LIMIT, "pro": PRO_TIER_LIMIT}.get(req.tier, PRO_PLUS_TIER_LIMIT)

    with _get_conn() as conn:
        _ensure_schema(conn)
        cur = conn.execute(
            "SELECT COUNT(*) as cnt FROM user_watchlist WHERE user_id = ?", (user_id,)
        )
        count = cur.fetchone()["cnt"]
        if count >= limit:
            raise HTTPException(
                status_code=400,
                detail=f"Watchlist limit reached ({limit} for {req.tier} tier). Remove a symbol first.",
            )
        try:
            conn.execute(
                "INSERT INTO user_watchlist (user_id, symbol, notes) VALUES (?, ?, ?)",
                (user_id, symbol, req.notes),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail=f"{symbol} already in watchlist")

    return {"user_id": user_id, "symbol": symbol, "status": "added"}


@router.delete("/watchlist/{symbol}")
def remove_from_watchlist(
    symbol: str,
    user: UserClaims = Depends(get_current_user),
):
    user_id = user.id
    symbol = symbol.upper()
    with _get_conn() as conn:
        _ensure_schema(conn)
        cur = conn.execute(
            "DELETE FROM user_watchlist WHERE user_id = ? AND symbol = ?",
            (user_id, symbol),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail=f"{symbol} not in watchlist")

    return {"user_id": user_id, "symbol": symbol, "status": "removed"}


@router.get("/watchlist")
def get_watchlist(user: UserClaims = Depends(get_current_user)):
    user_id = user.id
    with _get_conn() as conn:
        _ensure_schema(conn)
        rows = conn.execute(
            "SELECT symbol, added_at, notes FROM user_watchlist WHERE user_id = ? ORDER BY added_at DESC",
            (user_id,),
        ).fetchall()

    items = [dict(r) for r in rows]
    symbols = [r["symbol"] for r in rows]
    sector_info = _build_sector_breakdown(symbols)
    return {
        "user_id": user_id,
        "count": len(items),
        "symbols": items,
        **sector_info,
    }


@router.get("/watchlist/digests")
def get_watchlist_digests(user: UserClaims = Depends(get_current_user)):
    """Return Daily Brief digests for all symbols in the user's watchlist."""
    from services.digest.symbol_digest import build_symbol_digest

    user_id = user.id
    with _get_conn() as conn:
        _ensure_schema(conn)
        rows = conn.execute(
            "SELECT symbol FROM user_watchlist WHERE user_id = ? ORDER BY added_at DESC",
            (user_id,),
        ).fetchall()

    symbols = [r["symbol"] for r in rows]
    if not symbols:
        return {"user_id": user_id, "count": 0, "digests": []}

    digests = []
    for sym in symbols:
        try:
            digests.append(build_symbol_digest(sym))
        except Exception as exc:
            digests.append({"symbol": sym, "error": str(exc)})

    sector_info = _build_sector_breakdown(symbols)
    return {
        "user_id": user_id,
        "count": len(digests),
        "digests": digests,
        **sector_info,
    }


# ---------------------------------------------------------------------------
# Symbol universe (for the watchlist add typeahead / symbol pickers)
# ---------------------------------------------------------------------------

@router.get("/symbols")
def list_universe_symbols(user: UserClaims = Depends(get_current_user)):
    """The searchable NSE universe (config-driven via core.config.get_universe()).

    Small enough (~500 tickers) to return whole and filter client-side, so the watchlist
    add box can validate + autocomplete instead of accepting arbitrary free text."""
    try:
        from core.config import get_universe
        return {"symbols": get_universe()}
    except Exception:
        return {"symbols": []}


# ---------------------------------------------------------------------------
# Alert rule endpoints
# ---------------------------------------------------------------------------

VALID_ALERT_TYPES = {
    "price_spike", "volume_spike", "sentiment_shift", "regime_change", "earnings_near"
}


@router.post("/alerts/rules")
def create_alert_rule(
    req: AlertRuleRequest,
    user: UserClaims = Depends(get_current_user),
):
    if req.alert_type not in VALID_ALERT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid alert_type. Choose from: {sorted(VALID_ALERT_TYPES)}",
        )
    user_id = user.id
    symbol = req.symbol.strip().upper()

    with _get_conn() as conn:
        _ensure_schema(conn)
        cur = conn.execute(
            "INSERT INTO alert_rule (user_id, symbol, alert_type, threshold) VALUES (?, ?, ?, ?)",
            (user_id, symbol, req.alert_type, req.threshold),
        )
        conn.commit()
        rule_id = cur.lastrowid

    return {
        "rule_id": rule_id,
        "user_id": user_id,
        "symbol": symbol,
        "alert_type": req.alert_type,
        "threshold": req.threshold,
        "status": "created",
    }


@router.get("/alerts/rules")
def list_alert_rules(user: UserClaims = Depends(get_current_user)):
    user_id = user.id
    with _get_conn() as conn:
        _ensure_schema(conn)
        rows = conn.execute(
            "SELECT id, symbol, alert_type, threshold, enabled, created_at "
            "FROM alert_rule WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()

    return {"user_id": user_id, "count": len(rows), "rules": [dict(r) for r in rows]}


@router.delete("/alerts/rules/{rule_id}")
def delete_alert_rule(
    rule_id: int,
    user: UserClaims = Depends(get_current_user),
):
    user_id = user.id
    with _get_conn() as conn:
        _ensure_schema(conn)
        cur = conn.execute(
            "DELETE FROM alert_rule WHERE id = ? AND user_id = ?", (rule_id, user_id)
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Rule not found")

    return {"rule_id": rule_id, "status": "deleted"}


@router.get("/alerts/history")
def get_alert_history(
    user: UserClaims = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    unread_only: bool = Query(default=False),
):
    user_id = user.id
    with _get_conn() as conn:
        _ensure_schema(conn)
        query = (
            "SELECT id, symbol, alert_type, message, value, fired_at, acknowledged "
            "FROM alert_history WHERE user_id = ?"
        )
        params: list = [user_id]
        if unread_only:
            query += " AND acknowledged = 0"
        query += " ORDER BY fired_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()

    return {"user_id": user_id, "count": len(rows), "alerts": [dict(r) for r in rows]}


@router.post("/alerts/history/{alert_id}/ack")
def acknowledge_alert(
    alert_id: int,
    user: UserClaims = Depends(get_current_user),
):
    user_id = user.id
    with _get_conn() as conn:
        _ensure_schema(conn)
        cur = conn.execute(
            "UPDATE alert_history SET acknowledged = 1 WHERE id = ? AND user_id = ?",
            (alert_id, user_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Alert not found")

    return {"alert_id": alert_id, "status": "acknowledged"}
