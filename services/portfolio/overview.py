"""Connected Home fan-collect — composes existing analysis into one payload.

Each sub-block is wrapped independently: a failure in one block degrades that
block to an empty/default value rather than failing the whole page.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time as _time
from concurrent.futures import ThreadPoolExecutor
from datetime import date as _date
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger("stoxy.portfolio.overview")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"

_TOKEN_HINTS = ("token", "access_token", "403", "invalid token")


class TokenExpiredError(Exception):
    """Raised when holdings fetch fails due to an expired broker token."""


def _is_token_error(exc: Exception) -> bool:
    """Prefer the Kite typed exception; fall back to the keyword heuristic."""
    try:
        from kiteconnect.exceptions import TokenException
        if isinstance(exc, TokenException):
            return True
    except Exception:
        pass
    return any(h in str(exc).lower() for h in _TOKEN_HINTS)


def _guardian_alerts(user_id: str, limit: int = 5) -> list[dict]:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, rule_name, severity, intervention_message, created_at "
            "FROM guardian_events WHERE user_id = ? AND acknowledged = 0 "
            "ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def build_dna_block(
    health: dict,
    holdings_summary: list[dict],
    guardian_alerts: list[dict],
    events: dict,
    *,
    one_line_fn,
    tax_action: dict | None = None,
) -> dict:
    """Assemble the Layer-0 hero DNA block: transparent health score + a one-line DNA
    sentence + the prioritized "3 things to look at". `one_line_fn(facts) -> str` is
    injected so the overview can day-cache it; everything else is deterministic."""
    from services.portfolio.health_score import compute_health_score
    from services.portfolio.dna import three_things

    pm = (health or {}).get("portfolio_metrics", {}) or {}
    hs = compute_health_score(pm)

    # Facts for the one-liner (all optional; degrade gracefully).
    sect = [s for s in (health.get("sector_exposure") or []) if s.get("sector") != "Unknown"]
    mcx = health.get("market_cap_exposure") or []
    small_mid = sum(m["weight_pct"] for m in mcx if m.get("tier") in ("small", "mid"))
    large = sum(m["weight_pct"] for m in mcx if m.get("tier") == "large")
    cap_tilt = "small-cap-heavy" if small_mid >= 50 else ("large-cap-heavy" if large >= 60 else None)
    pdet = health.get("positions_detail") or []
    top_rc = max(
        (p for p in pdet if p.get("risk_contribution_pct") is not None),
        key=lambda p: p["risk_contribution_pct"], default=None,
    )
    losers = [h for h in holdings_summary if h.get("pnl_pct") is not None and h["pnl_pct"] < 0]
    biggest_loser = min(losers, key=lambda h: h["pnl_pct"], default=None)
    div = pm.get("diversification", {}) or {}
    facts = {
        "top_sector": sect[0]["sector"] if sect else None,
        "top_sector_pct": sect[0]["weight_pct"] if sect else 0.0,
        "cap_tilt": cap_tilt,
        "top_risk_contributor": top_rc["symbol"] if top_rc else None,
        "biggest_loser": biggest_loser["symbol"] if biggest_loser else None,
        "effective_n": div.get("effective_n", 0.0),
        "n_positions": div.get("n_positions", len(holdings_summary)),
    }
    one_line = one_line_fn(facts)
    tt = three_things({
        "health": health,
        "holdings_summary": holdings_summary,
        "guardian_alerts": guardian_alerts,
        "events": events,
        "tax_action": tax_action,
    })
    return {"health": hs, "one_line": one_line, "three_things": tt}


@lru_cache(maxsize=512)
def _one_line_cached(user_id: str, day: str, facts_json: str) -> str:
    """Day-scoped per-user cache for the LLM one-liner (D4/ADD-5: lazy + day-cache,
    keeps the LLM + beta fetch off the sync path, auto-invalidates daily)."""
    from services.portfolio.dna import compose_one_line
    return compose_one_line(json.loads(facts_json))


def _capture_and_attach_trend(user_id: str, dna: dict) -> None:
    """V5 — opportunistic daily health snapshot + trend attach. Records today's score
    (idempotent per day) and, once ≥2 days exist, attaches {spark, delta_7d, as_of} to
    dna.health.trend for the sparkline. Fully failure-safe (wrapped by the caller too)."""
    health = (dna or {}).get("health") or {}
    score = health.get("score")
    if score is None:
        return
    from services.portfolio.health_history import record_health_snapshot, get_health_trend
    record_health_snapshot(user_id, score)
    trend = get_health_trend(user_id)
    if trend:
        health["trend"] = trend


def _has_trade_history(user_id: str) -> bool:
    """True iff the user has ≥1 imported trade. Trade-derived capability (XIRR,
    performance, attribution, behavioral, bleed, tax) needs this — layers use the flag
    to show an 'Import trades to unlock …' CTA instead of a blank/₹0 (PR-3)."""
    conn = sqlite3.connect(str(_DB_PATH))
    try:
        row = conn.execute(
            "SELECT 1 FROM user_trade_history WHERE user_id = ? LIMIT 1", (user_id,)
        ).fetchone()
        return row is not None
    except Exception as exc:
        logger.debug("has_trade_history check failed for %s: %s", user_id, exc)
        return False
    finally:
        conn.close()


def _nearest_tax_action(user_id: str) -> dict | None:
    """The nearest LTCG crossover for the DNA "3 things" (Axis-B).

    Reads persisted open lots directly (single indexed SELECT) — deliberately NOT
    the full harvest recommender, which re-fetches holdings + rebuilds the FIFO
    ledger and would contend for the overview's parallel-block deadline. The full
    tax picture (losses, harvest opportunities) lives in the lazy `/portfolio/attention`
    feed; the hero just surfaces the single most time-critical deadline.

    Returns {text, href, days_to_ltcg} or None. No BUY/SELL/HOLD language. Degrades to
    None when no ledger has been persisted yet (the feed builds it on first tax view)."""
    from services.tax.lot_ledger import _current_fy
    conn = sqlite3.connect(str(_DB_PATH))
    try:
        rows = conn.execute(
            "SELECT symbol, lot_open_ts FROM user_tax_lots "
            "WHERE user_id = ? AND fy = ? AND lot_close_ts IS NULL AND ltcg_eligible = 0",
            (user_id, _current_fy()),
        ).fetchall()
    except Exception as exc:
        logger.debug("nearest_tax_action query failed for %s: %s", user_id, exc)
        return None
    finally:
        conn.close()

    today = _date.today()
    best: tuple[str, int] | None = None
    for symbol, open_ts in rows:
        try:
            open_date = _date.fromisoformat(str(open_ts)[:10])
        except Exception:
            continue
        days_to_ltcg = 365 - (today - open_date).days
        if days_to_ltcg < 0:
            continue  # already LTCG-eligible (belt-and-suspenders vs the ltcg_eligible flag)
        if best is None or days_to_ltcg < best[1]:
            best = (symbol, days_to_ltcg)

    if best is None:
        return None
    return {
        "text": f"{best[0]}: {best[1]}d to LTCG eligibility",
        "href": "#attention",
        "days_to_ltcg": best[1],
    }


def _coverage_flags(symbols: list[str]) -> dict[str, str]:
    """Return {symbol: 'READY'|'NO_MODEL'} from the coverage map. Coverage-driven."""
    try:
        from core.config import load_stocks_config
        from stocks.models.coverage_map import get_coverage_summary
        cov = get_coverage_summary(load_stocks_config())
        ready: set[str] = set()
        for key, cell in cov.get("cells", {}).items():
            if cell.get("status") == "READY":
                ready.add(str(cell.get("symbol") or key.split("|")[0]))
        return {s: ("READY" if s in ready else "NO_MODEL") for s in symbols}
    except Exception as exc:
        logger.debug("coverage flags failed: %s", exc)
        return {s: "NO_MODEL" for s in symbols}


def _safe(fn, default):
    try:
        return fn()
    except Exception as exc:
        logger.warning("overview sub-call failed: %s", exc)
        return default


def _valid_health(health: Any) -> dict | None:
    """Return the health block only when it carries the full decomposition contract;
    otherwise None.

    ``decompose_from_holdings`` degrades to three shapes that all lack ``portfolio_metrics``
    (and every sibling key the intelligence panels read): ``{}`` (raised / missed the
    wall-clock deadline), ``{"error": ...}`` (e.g. non-positive notional), and
    ``{"status": "no_holdings"}``. Two of those are *truthy*, so returning them verbatim
    lets the frontend's ``!!health`` gate pass and then crash the panels on the missing
    keys. A successful decompose always emits ``portfolio_metrics`` atomically with the
    rest of the contract, so its presence is a sound completeness marker. Surfacing None
    for any degraded shape keeps the gate honest and drives the graceful 'still computing'
    state instead of a white-screen."""
    if isinstance(health, dict) and "portfolio_metrics" in health:
        return health
    return None


def build_portfolio_overview(user_id: str, *, tier: str = "free") -> dict[str, Any]:
    from services.portfolio.sync import get_holdings_for_user

    try:
        rows, as_of, stale = get_holdings_for_user(user_id)
    except Exception as exc:
        if _is_token_error(exc):
            raise TokenExpiredError(str(exc)) from exc
        raise

    if not rows:
        return {"status": "no_holdings", "as_of": as_of, "stale": stale}

    symbols = [r["symbol"] for r in rows if r.get("symbol")]

    from services.risk.portfolio_decomposer import decompose_from_holdings
    from services.events.builder import get_portfolio_events
    from services.brief.builder import get_daily_brief

    # All sub-calls are independent — run them in parallel.
    # Events gets a hard wall-clock deadline (yfinance per symbol can stall);
    # the others are local/cheap and finish well within that window.
    # Trade-history (Axis-B) is resolved up front so the tax sub-call can gate on it.
    has_trade = _safe(lambda: _has_trade_history(user_id), False)

    _DEADLINE = 3.5  # seconds total wall-clock budget for the parallel block
    pool = ThreadPoolExecutor(max_workers=6)
    t_start = _time.monotonic()
    f_health   = pool.submit(_safe, lambda: decompose_from_holdings(rows), {})
    f_guardian = pool.submit(_safe, lambda: _guardian_alerts(user_id), [])
    f_brief    = pool.submit(_safe, lambda: get_daily_brief(user_id, tier=tier), {})
    f_flags    = pool.submit(_safe, lambda: _coverage_flags(symbols) if tier == "pro+" else {}, {})
    f_events   = pool.submit(_safe, lambda: get_portfolio_events(user_id, days=21), {"events": []})
    f_tax      = pool.submit(_safe, lambda: _nearest_tax_action(user_id) if has_trade else None, None)
    pool.shutdown(wait=False)

    def _get(future, default, *, deadline: float):
        remaining = max(0.0, deadline - _time.monotonic())
        try:
            return future.result(timeout=remaining)
        except Exception:
            return default

    deadline = t_start + _DEADLINE
    health   = _get(f_health,   {},            deadline=deadline)
    guardian = _get(f_guardian, [],            deadline=deadline)
    brief    = _get(f_brief,    {},            deadline=deadline)
    flags    = _get(f_flags,    {},            deadline=deadline)
    events   = _get(f_events,   {"events": []}, deadline=deadline)
    tax_action = _get(f_tax,    None,          deadline=deadline)

    def _pnl_pct(r: dict) -> float | None:
        ltp = r.get("ltp")
        avg = r.get("avg_price")
        if ltp is None or avg is None or avg <= 0:
            return None
        return round((ltp - avg) / avg * 100, 2)

    holdings_summary = [
        {
            "symbol": r["symbol"],
            "qty": r.get("qty"),
            "ltp": r.get("ltp"),
            "avg_price": r.get("avg_price"),
            "pnl": r.get("pnl"),
            "pnl_pct": _pnl_pct(r),
            "day_change": r.get("day_change"),
            "ml_coverage": flags.get(r["symbol"]),
        }
        for r in rows
    ]

    dna = _safe(
        lambda: build_dna_block(
            health, holdings_summary, guardian, events,
            one_line_fn=lambda facts: _one_line_cached(
                user_id, _date.today().isoformat(), json.dumps(facts, sort_keys=True)
            ),
            tax_action=tax_action,
        ),
        {},
    )
    # V5 — opportunistic daily health snapshot + trend attach (failure-safe; never blocks the page).
    _safe(lambda: _capture_and_attach_trend(user_id, dna), None)

    return {
        "as_of": as_of,
        "stale": stale,
        "health": _valid_health(health),
        "events": events,
        "guardian_alerts": guardian,
        "brief_teaser": brief.get("teaser"),
        "holdings_summary": holdings_summary,
        "user_tier": tier,
        "has_trade_history": has_trade,
        "dna": dna,
    }
