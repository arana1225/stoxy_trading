"""
Multi-Account / Family View — P3.5

Consent-based account linking and consolidated holdings + risk view.
Only accepted links are included in consolidated views.

No automatic data sharing — member must explicitly accept via consent token.
"""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

_DB_PATH = "storage/stoxy.db"
_IST = timezone(timedelta(hours=5, minutes=30))


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# Link management
# ---------------------------------------------------------------------------

def invite_family_member(owner_user_id: str, member_user_id: str, display_name: str = "") -> dict:
    """
    Owner invites member_user_id to link accounts.
    Returns a consent_token the owner shares with the member out-of-band.
    """
    token = secrets.token_urlsafe(24)
    with _db() as conn:
        try:
            conn.execute(
                """INSERT INTO family_links(owner_user_id, member_user_id, display_name, status, consent_token)
                   VALUES (?, ?, ?, 'pending', ?)""",
                (owner_user_id, member_user_id, display_name or "Family Member", token),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            # Already exists — re-issue a fresh token for pending links
            conn.execute(
                """UPDATE family_links SET consent_token=?, status='pending', consented_at=NULL
                   WHERE owner_user_id=? AND member_user_id=? AND status IN ('pending','revoked')""",
                (token, owner_user_id, member_user_id),
            )
            conn.commit()
    return {"consent_token": token, "member_user_id": member_user_id}


def accept_family_invite(member_user_id: str, consent_token: str) -> dict:
    """Member accepts an invite using the consent token."""
    now = datetime.now(_IST).isoformat()
    with _db() as conn:
        row = conn.execute(
            "SELECT id, owner_user_id FROM family_links WHERE member_user_id=? AND consent_token=? AND status='pending'",
            (member_user_id, consent_token),
        ).fetchone()
        if not row:
            return {"accepted": False, "reason": "invalid_or_expired_token"}
        conn.execute(
            "UPDATE family_links SET status='accepted', consented_at=? WHERE id=?",
            (now, row["id"]),
        )
        conn.commit()
    return {"accepted": True, "owner_user_id": row["owner_user_id"]}


def revoke_family_link(requesting_user_id: str, link_id: int) -> dict:
    """Either owner or member can revoke a link."""
    now = datetime.now(_IST).isoformat()
    with _db() as conn:
        result = conn.execute(
            """UPDATE family_links SET status='revoked', revoked_at=?
               WHERE id=? AND (owner_user_id=? OR member_user_id=?) AND status='accepted'""",
            (now, link_id, requesting_user_id, requesting_user_id),
        )
        conn.commit()
        return {"revoked": result.rowcount > 0}


def get_family_links(user_id: str) -> dict:
    """Returns links where user is owner or member."""
    with _db() as conn:
        owned = conn.execute(
            "SELECT id, member_user_id, display_name, status, consented_at, created_at FROM family_links WHERE owner_user_id=? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
        memberships = conn.execute(
            "SELECT id, owner_user_id, display_name, status, consented_at, created_at FROM family_links WHERE member_user_id=? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    return {
        "owned_links": [dict(r) for r in owned],
        "member_of": [dict(r) for r in memberships],
    }


# ---------------------------------------------------------------------------
# Consolidated holdings
# ---------------------------------------------------------------------------

def _load_user_holdings(user_id: str) -> list[dict]:
    """Load holdings from broker cache or trade history fallback."""
    try:
        with _db() as conn:
            rows = conn.execute(
                """SELECT symbol, qty, avg_price, ltp, pnl, day_change
                   FROM holdings_cache WHERE user_id=? ORDER BY symbol""",
                (user_id,),
            ).fetchall()
            if rows:
                return [dict(r) for r in rows]
    except Exception:
        pass

    # Fallback: aggregate from trade history
    try:
        with _db() as conn:
            rows = conn.execute(
                """SELECT symbol,
                          SUM(CASE WHEN side='buy' THEN qty ELSE -qty END) as net_qty,
                          AVG(CASE WHEN side='buy' THEN price END) as avg_price
                   FROM user_trade_history
                   WHERE user_id=?
                   GROUP BY symbol
                   HAVING net_qty > 0""",
                (user_id,),
            ).fetchall()
            return [
                {
                    "symbol": r["symbol"],
                    "qty": r["net_qty"],
                    "avg_price": r["avg_price"] or 0,
                    "ltp": r["avg_price"] or 0,
                    "pnl": 0,
                    "day_change": 0,
                }
                for r in rows
            ]
    except Exception as e:
        logger.debug("Trade history fallback failed for %s: %s", user_id, e)
        return []


def _compute_sector_exposure(consolidated: list[dict]) -> dict[str, float]:
    """Returns sector → total_value mapping using a simple symbol→sector map."""
    sector_map: dict[str, str] = {
        "HDFCBANK": "Financials", "ICICIBANK": "Financials", "AXISBANK": "Financials",
        "KOTAKBANK": "Financials", "SBIN": "Financials", "BAJFINANCE": "Financials",
        "BAJAJFINSV": "Financials", "RELIANCE": "Energy", "ONGC": "Energy",
        "NTPC": "Utilities", "POWERGRID": "Utilities", "ADANIGREEN": "Utilities",
        "TCS": "Technology", "INFY": "Technology", "WIPRO": "Technology",
        "HCLTECH": "Technology", "TECHM": "Technology",
        "HINDUNILVR": "FMCG", "ITC": "FMCG", "NESTLEIND": "FMCG",
        "TATAMOTORS": "Auto", "M&M": "Auto", "MARUTI": "Auto",
        "TATASTEEL": "Metals", "JSWSTEEL": "Metals",
        "SUNPHARMA": "Pharma", "DRREDDY": "Pharma", "CIPLA": "Pharma",
        "APOLLOHOSP": "Healthcare",
        "ASIANPAINT": "Consumer Discretionary", "TITAN": "Consumer Discretionary",
        "LT": "Industrials", "LTIM": "Technology",
    }
    exposure: dict[str, float] = defaultdict(float)
    for h in consolidated:
        sector = sector_map.get(h["symbol"], "Other")
        exposure[sector] += h["total_value"]
    return dict(sorted(exposure.items(), key=lambda x: -x[1]))


def get_family_consolidated(owner_user_id: str, force_refresh: bool = False) -> dict:
    """
    Build a consolidated holdings + risk view across owner + all accepted members.
    """
    today = date.today().isoformat()

    if not force_refresh:
        with _db() as conn:
            row = conn.execute(
                "SELECT holdings_json, risk_json, generated_at FROM family_snapshots WHERE owner_user_id=? AND snapshot_date=?",
                (owner_user_id, today),
            ).fetchone()
            if row:
                return {
                    "holdings": json.loads(row["holdings_json"]),
                    "risk": json.loads(row["risk_json"]),
                    "generated_at": row["generated_at"],
                    "cached": True,
                }

    # Collect all accepted member user IDs (including owner)
    with _db() as conn:
        members = conn.execute(
            "SELECT member_user_id, display_name FROM family_links WHERE owner_user_id=? AND status='accepted'",
            (owner_user_id,),
        ).fetchall()

    accounts = [(owner_user_id, "You")] + [(r["member_user_id"], r["display_name"]) for r in members]

    # Aggregate holdings across all accounts
    symbol_agg: dict[str, dict[str, Any]] = {}
    per_account: list[dict] = []

    for uid, name in accounts:
        holdings = _load_user_holdings(uid)
        account_total = 0.0
        for h in holdings:
            sym = h["symbol"]
            val = h["qty"] * h["ltp"] if h["ltp"] else h["qty"] * h["avg_price"]
            account_total += val
            if sym not in symbol_agg:
                symbol_agg[sym] = {"symbol": sym, "total_qty": 0, "total_value": 0.0, "accounts": []}
            symbol_agg[sym]["total_qty"] += h["qty"]
            symbol_agg[sym]["total_value"] += val
            symbol_agg[sym]["accounts"].append(name)
        per_account.append({"name": name, "user_id": uid, "total_value": round(account_total, 2)})

    consolidated = sorted(symbol_agg.values(), key=lambda x: -x["total_value"])
    total_portfolio_value = sum(h["total_value"] for h in consolidated)

    # Add weight %
    for h in consolidated:
        h["total_value"] = round(h["total_value"], 2)
        h["weight_pct"] = round(h["total_value"] / total_portfolio_value * 100, 2) if total_portfolio_value > 0 else 0
        h["accounts"] = list(set(h["accounts"]))

    # Risk metrics
    sector_exposure = _compute_sector_exposure(consolidated)
    top_3_weight = sum(h["weight_pct"] for h in consolidated[:3])
    concentration_warnings = []
    if top_3_weight > 50:
        concentration_warnings.append(f"Top 3 holdings represent {top_3_weight:.1f}% of total portfolio.")
    for h in consolidated:
        if h["weight_pct"] > 20:
            concentration_warnings.append(f"{h['symbol']} is {h['weight_pct']:.1f}% of total — high concentration.")

    risk = {
        "total_value": round(total_portfolio_value, 2),
        "account_count": len(accounts),
        "symbol_count": len(consolidated),
        "top_3_weight_pct": round(top_3_weight, 2),
        "concentration_warnings": concentration_warnings,
        "sector_exposure": {k: round(v, 2) for k, v in sector_exposure.items()},
        "per_account": per_account,
    }

    holdings_json = json.dumps(consolidated)
    risk_json = json.dumps(risk)
    now = datetime.now(_IST).isoformat()

    with _db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO family_snapshots(owner_user_id, snapshot_date, holdings_json, risk_json, generated_at)
               VALUES (?, ?, ?, ?, ?)""",
            (owner_user_id, today, holdings_json, risk_json, now),
        )
        conn.commit()

    return {
        "holdings": consolidated,
        "risk": risk,
        "generated_at": now,
        "cached": False,
    }
