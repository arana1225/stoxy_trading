"""
Holdings-Aware Daily Brief — P2.4

Builds a personalized morning brief for a user scoped to their live holdings.

Four sections:
  1. Market Context  — NIFTY regime, advance/decline, VIX proxy
  2. Events on My Holdings — earnings / corp-actions / insider within 21 days
  3. Probability Deltas — READY coverage cells for held symbols
  4. Action Items — Socratic prompts only (no imperatives)

LLM: Sonnet via complete_with_tools + output_guard.
Cache: one brief per (user_id, IST date) persisted in daily_briefs table.
Job: driven by scripts/generate_briefs.py at 08:30 IST.

Public API:
    get_daily_brief(user_id, tier, force_refresh=False) → dict
    build_daily_brief(user_id) → dict
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("stoxy.brief.builder")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"

# Indian Standard Time = UTC+5:30
_IST = timezone(timedelta(hours=5, minutes=30))

_TEASER_MAX_CHARS = 160
_FREE_TIER_TEASER_ONLY = True


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _db_conn() -> sqlite3.Connection:
    import os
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


def _ist_today() -> str:
    """Return today's date in IST as YYYY-MM-DD."""
    return datetime.now(_IST).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Data fetching helpers
# ---------------------------------------------------------------------------

def _get_holdings(user_id: str) -> List[Dict[str, Any]]:
    try:
        from services.portfolio.sync import get_holdings_for_user
        rows, _, _ = get_holdings_for_user(user_id)
        return rows or []
    except Exception as exc:
        logger.debug("get_holdings for brief failed: %s", exc)
        return []


_ADVICE_TOKENS = ("buy ", "sell ", "hold ", "book profit", "exit ", "accumulate ", "add more")


def _sanitize_action_items(items: List[str]) -> List[str]:
    """Keep Socratic/observational items only; drop advice imperatives (SEBI)."""
    safe = []
    for it in items:
        low = it.lower().strip()
        if any(tok in low for tok in _ADVICE_TOKENS):
            continue
        safe.append(it)
    return safe


def _get_market_context() -> Dict[str, Any]:
    """Get NIFTY regime, top-level market stats, and global indices snapshot."""
    ctx: Dict[str, Any] = {}
    try:
        import pandas as pd
        # Try reading the last row from any NIFTY index parquet
        nifty_path = _REPO_ROOT / "stocks" / "outputs" / "ohlcv_raw" / "NIFTY50_ohlcv.parquet"
        if nifty_path.exists():
            df = pd.read_parquet(nifty_path, columns=["close"])
            if len(df) >= 2:
                latest = float(df["close"].iloc[-1])
                prev = float(df["close"].iloc[-2])
                ctx["nifty_close"] = round(latest, 2)
                ctx["nifty_change_pct"] = round((latest - prev) / prev * 100, 2)
    except Exception:
        pass

    try:
        from stocks.models.predict_xgboost import detect_regime
        import pandas as pd
        nifty_path = _REPO_ROOT / "stocks" / "outputs" / "ohlcv_raw" / "NIFTY50_ohlcv.parquet"
        if nifty_path.exists():
            df = pd.read_parquet(nifty_path)
            ctx["regime"] = detect_regime(df)
    except Exception:
        ctx["regime"] = "UNKNOWN"

    try:
        from services.brief.global_indices import get_global_market_snapshot
        snap = get_global_market_snapshot()
        ctx["gift_nifty"] = snap.get("gift_nifty")
        ctx["global_indices"] = snap.get("global_indices", [])
    except Exception as exc:
        logger.debug("global snapshot merge failed: %s", exc)

    return ctx


def _get_events_for_holdings(symbols: List[str], days: int = 21) -> List[Dict[str, Any]]:
    """Get upcoming earnings + corporate actions for held symbols."""
    events: List[Dict[str, Any]] = []
    if not symbols:
        return events

    try:
        from services.digest.earnings_calendar import get_earnings_calendar
        cal = get_earnings_calendar(symbols, days_ahead=days)
        for item in cal.get("events", []):
            events.append({
                "symbol": item.get("symbol"),
                "event_type": "earnings",
                "detail": f"Earnings expected ~{item.get('expected_date', '?')}; "
                          f"hist avg move ±{item.get('avg_abs_move_pct', 0):.1f}%",
                "days_away": item.get("days_away"),
            })
    except Exception as exc:
        logger.debug("earnings calendar for brief failed: %s", exc)

    # Corporate actions from feature parquets
    try:
        import pandas as pd
        from datetime import date
        today = date.today()
        for sym in symbols:
            path = _REPO_ROOT / "stocks" / "outputs" / "features" / f"{sym}_features.parquet"
            if not path.exists():
                continue
            try:
                df = pd.read_parquet(path)
                if "corp_action_flag" not in df.columns:
                    continue
                if "date" not in df.columns:
                    continue
                df["date"] = pd.to_datetime(df["date"])
                future = df[df["date"].dt.date > today].head(5)
                for _, row in future.iterrows():
                    if row.get("corp_action_flag", 0):
                        events.append({
                            "symbol": sym,
                            "event_type": "corp_action",
                            "detail": f"Corporate action flagged on {row['date'].date()}",
                            "days_away": (row["date"].date() - today).days,
                        })
            except Exception:
                continue
    except Exception as exc:
        logger.debug("corp action events for brief failed: %s", exc)

    # Sort by days_away
    events.sort(key=lambda e: e.get("days_away") or 999)
    return events


def _get_probability_deltas(symbols: List[str]) -> List[Dict[str, Any]]:
    """Get READY-cell predictions for held symbols (short horizon = 5d)."""
    deltas: List[Dict[str, Any]] = []
    if not symbols:
        return deltas

    try:
        from stocks.models.coverage_map import get_coverage_map
        from stocks.models.predict_targeted import predict_targeted
        coverage = get_coverage_map()

        for sym in symbols[:10]:  # cap at 10 to avoid long generation times
            cell = coverage.get(sym, {}).get("excess_return", {}).get(5)
            if cell and cell.get("status") == "READY":
                try:
                    result = predict_targeted(sym, target_type="excess_return", horizon=5)
                    if result and result.get("status") != "NO_TRADE":
                        deltas.append({
                            "symbol": sym,
                            "horizon": 5,
                            "direction": result.get("direction"),
                            "confidence": result.get("confidence"),
                            "target_type": "excess_return",
                        })
                except Exception:
                    pass
    except Exception as exc:
        logger.debug("probability deltas for brief failed: %s", exc)

    return deltas


# ---------------------------------------------------------------------------
# Brief generation
# ---------------------------------------------------------------------------

def _build_brief_prompt(
    user_id: str,
    holdings: List[Dict[str, Any]],
    market_ctx: Dict[str, Any],
    events: List[Dict[str, Any]],
    prob_deltas: List[Dict[str, Any]],
) -> str:
    held_symbols = [h.get("symbol", "") for h in holdings]
    total_value = sum(
        (h.get("qty", 0) or 0) * ((h.get("ltp") or h.get("avg_price")) or 0)
        for h in holdings
    )

    parts = [
        f"Today is {_ist_today()} (IST).",
        f"User holds {len(holdings)} positions worth approx ₹{total_value:,.0f}.",
        f"Held symbols: {', '.join(held_symbols[:15])}." if held_symbols else "",
        f"Market regime: {market_ctx.get('regime', 'UNKNOWN')}.",
    ]
    if market_ctx.get("nifty_change_pct") is not None:
        parts.append(f"NIFTY last close: ₹{market_ctx.get('nifty_close', '?')}, "
                     f"change: {market_ctx.get('nifty_change_pct', 0):+.2f}%.")

    if events:
        event_lines = "; ".join(
            f"{e['symbol']} — {e['event_type']} in {e.get('days_away', '?')}d ({e['detail']})"
            for e in events[:5]
        )
        parts.append(f"Upcoming events on holdings: {event_lines}.")
    else:
        parts.append("No major upcoming events on holdings in the next 21 days.")

    if prob_deltas:
        delta_lines = "; ".join(
            f"{d['symbol']} {d['direction']} ({d['confidence']:.0%} conf, {d['horizon']}d)"
            for d in prob_deltas
        )
        parts.append(f"Model signals where governance gates passed: {delta_lines}.")
    else:
        parts.append("No governance-passing ML signals available for held symbols today.")

    parts.append(
        "Write a concise 4-section Holdings-Aware Daily Brief:\n"
        "1. Market Context (2 sentences — regime, NIFTY, macro mood).\n"
        "2. Events on My Holdings (list, or 'No events this week').\n"
        "3. Model Signals (list signals where gates passed; if none, say 'No READY signals today').\n"
        "4. Questions to Reflect On (2–3 Socratic questions about the user's positions — "
        "never imperative, never 'you should', never 'sell/buy X').\n"
        "Keep the whole brief under 300 words. Disclaimer will be appended automatically."
    )

    return " ".join(p for p in parts if p)


def _generate_brief_narrative(
    user_id: str,
    holdings: List[Dict[str, Any]],
    market_ctx: Dict[str, Any],
    events: List[Dict[str, Any]],
    prob_deltas: List[Dict[str, Any]],
) -> tuple[Optional[str], List[Dict[str, Any]]]:
    """Call Sonnet with tools; return (narrative, tool_calls_log)."""
    tool_calls_log: List[Dict[str, Any]] = []
    try:
        from services.llm.claude_provider import complete_with_tools, _get_client
        from services.llm.tool_catalog import TOOL_DEFINITIONS, dispatch_tool
        from services.llm.output_guard import guard
        import functools

        if _get_client() is None:
            return None, []

        prompt = _build_brief_prompt(user_id, holdings, market_ctx, events, prob_deltas)
        handler = functools.partial(dispatch_tool, user_id=user_id)

        def logging_handler(name: str, inputs: dict) -> dict:
            result = handler(name, inputs)
            tool_calls_log.append({
                "tool": name,
                "input": inputs,
                "output_summary": str(result)[:200],
            })
            return result

        reply = complete_with_tools(
            messages=[{"role": "user", "content": prompt}],
            tools=TOOL_DEFINITIONS,
            tool_handler=logging_handler,
            model="claude-sonnet-4-6",
            max_tokens=600,
            temperature=0.3,
        )
        if not reply:
            return None, tool_calls_log

        narrative = guard(reply, tool_data={})
        return narrative, tool_calls_log

    except Exception as exc:
        logger.warning("brief narrative generation failed: %s", exc)
        return None, tool_calls_log


def _make_teaser(narrative: Optional[str], events: List[Dict[str, Any]], market_ctx: Dict[str, Any]) -> str:
    """Extract a one-line teaser from the narrative or build a fallback."""
    if narrative:
        # Take first sentence
        first = narrative.split(".")[0].strip()
        if len(first) <= _TEASER_MAX_CHARS:
            return first + "."
        return first[:_TEASER_MAX_CHARS - 3] + "..."

    regime = market_ctx.get("regime", "Unknown")
    n_events = len(events)
    return f"Market regime: {regime}. {n_events} event(s) on your holdings in the next 21 days."


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _load_cached_brief(user_id: str, brief_date: str) -> Optional[Dict[str, Any]]:
    conn = _db_conn()
    try:
        row = conn.execute(
            "SELECT * FROM daily_briefs WHERE user_id=? AND brief_date=?",
            (user_id, brief_date),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return dict(row)


def _persist_brief(brief_id: str, user_id: str, brief_date: str, data: Dict[str, Any]) -> None:
    conn = _db_conn()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO daily_briefs
              (id, user_id, brief_date, market_context, holdings_events,
               probability_deltas, action_items, narrative, teaser,
               tier_required, generated_at, tool_calls_log)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                brief_id,
                user_id,
                brief_date,
                json.dumps(data.get("market_context", {})),
                json.dumps(data.get("holdings_events", [])),
                json.dumps(data.get("probability_deltas", [])),
                json.dumps(data.get("action_items", [])),
                data.get("narrative"),
                data.get("teaser"),
                "pro",
                datetime.now(timezone.utc).isoformat(),
                json.dumps(data.get("tool_calls_log", [])),
            ),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_daily_brief(user_id: str) -> Dict[str, Any]:
    """Build a fresh brief for user_id; persist and return it."""
    brief_date = _ist_today()
    brief_id = str(uuid.uuid4())

    holdings = _get_holdings(user_id)
    symbols = [h.get("symbol", "") for h in holdings if h.get("symbol")]

    market_ctx = _get_market_context()
    events = _get_events_for_holdings(symbols)
    prob_deltas = _get_probability_deltas(symbols)

    narrative, tool_calls_log = _generate_brief_narrative(
        user_id, holdings, market_ctx, events, prob_deltas
    )
    teaser = _make_teaser(narrative, events, market_ctx)

    # Extract Socratic questions from narrative as action_items; apply SEBI guard
    action_items: List[str] = []
    if narrative:
        lines = narrative.split("\n")
        for line in lines:
            stripped = line.strip().lstrip("-• ").strip()
            if stripped.endswith("?") and len(stripped) > 20:
                action_items.append(stripped)
    action_items = _sanitize_action_items(action_items)

    # News bucketed for this user's held symbols
    news: Dict[str, Any] = {"general": [], "economy": [], "corporate": [], "watchlist": []}
    try:
        from services.brief.news_for_brief import get_news_for_brief
        news = get_news_for_brief(user_id, symbols)
    except Exception as exc:
        logger.debug("news_for_brief failed: %s", exc)

    data = {
        "brief_id": brief_id,
        "user_id": user_id,
        "brief_date": brief_date,
        "market_context": market_ctx,
        "holdings_events": events,
        "probability_deltas": prob_deltas,
        "action_items": action_items,
        "narrative": narrative,
        "teaser": teaser,
        "news": news,
        "tier_required": "pro",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tool_calls_log": tool_calls_log,
    }

    _persist_brief(brief_id, user_id, brief_date, data)
    return data


def get_daily_brief(user_id: str, tier: str = "free", force_refresh: bool = False) -> Dict[str, Any]:
    """
    Return today's brief for user_id.
    - Checks cache first (one brief per user per IST day).
    - force_refresh=True bypasses cache.
    - Free tier receives teaser only; Pro/Pro+ get full narrative.
    """
    brief_date = _ist_today()

    if not force_refresh:
        cached = _load_cached_brief(user_id, brief_date)
        if cached:
            return _format_response(cached, tier)

    data = build_daily_brief(user_id)
    return _format_response(data, tier)


def _format_response(data: Dict[str, Any], tier: str) -> Dict[str, Any]:
    """Apply tier gating: free sees teaser only."""
    is_free = tier == "free"
    resp = {
        "brief_date": data.get("brief_date") or data.get("brief_date"),
        "generated_at": data.get("generated_at"),
        "teaser": data.get("teaser"),
        "tier_required": "pro",
    }
    if not is_free:
        resp["market_context"] = _maybe_json(data.get("market_context"))
        resp["holdings_events"] = _maybe_json(data.get("holdings_events")) or []
        resp["probability_deltas"] = _maybe_json(data.get("probability_deltas")) or []
        resp["action_items"] = _maybe_json(data.get("action_items")) or []
        resp["narrative"] = data.get("narrative")
        resp["news"] = _maybe_json(data.get("news")) or {"general": [], "economy": [], "corporate": [], "watchlist": []}
    else:
        resp["upgrade_note"] = "Upgrade to Pro to see the full brief."

    resp["disclaimer"] = (
        "This brief is generated for informational purposes only. "
        "It does not constitute investment advice. "
        "Stoxy is not a SEBI-registered Research Analyst or Investment Adviser. "
        "Past signals do not guarantee future results. Consult a SEBI-registered adviser before investing."
    )
    return resp


def _maybe_json(val: Any) -> Any:
    if isinstance(val, (dict, list)):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return val
    return val
