"""Phase 6 — Freshness Router.

Implements the §3.8 routing rule. Decides whether a query goes to the
live-fetch arm or stays on the fast (cached signal/doc) path.

Routing rule (§3.8, verbatim):
    if market_closed and not any(has_filing_since_last_sync(t) for t in tickers):
        return FAST            # off-hours short-circuit — biggest cost saver
    if intent == FRESH:
        return LIVE_FETCH      # explicit freshness intent always fetches
    for t in tickers:
        if abnormal_state(t):
            return LIVE_FETCH  # analytical query escalated by abnormal ticker
    return FAST

Abnormal-state thresholds (§3.8 starting values — tune against the eval set):
  - Momentum 1d signal score ≤ 2 or ≥ 8  (proxy for ≥ 3%/5% intraday move)
  - Liquidity signal score ≥ 8           (proxy for ≥ 2.5× volume vs 20-day avg)
  - New filing/announcement within last 6h

Error asymmetry (§3.8): false live-fetch (fetched when cache would do) costs
latency and money; false fast-path (served cache when stock is active) costs
user trust. Bias toward fetching when uncertain on active stocks.

Public API
----------
    route_for_freshness(intent, tickers) → Literal["FAST", "LIVE_FETCH"]
    is_market_closed() → bool
    has_filing_since_last_sync(ticker) → bool
    abnormal_state(ticker) → bool
"""
from __future__ import annotations

import datetime
import logging
import pathlib
from typing import Any

logger = logging.getLogger("stoxy.chat.freshness_router")

# ---------------------------------------------------------------------------
# NSE market hours (IST)
# ---------------------------------------------------------------------------

_IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
_MARKET_OPEN_H, _MARKET_OPEN_M = 9, 15
_MARKET_CLOSE_H, _MARKET_CLOSE_M = 15, 30

# ---------------------------------------------------------------------------
# NSE public holidays — loaded from config/nse_holidays.yaml at import time.
# Patchable in tests via unittest.mock.patch("services.chat.freshness_router._NSE_HOLIDAYS_IST").
# Must be updated annually; the config file documents the update process.
# ---------------------------------------------------------------------------

def _load_nse_holidays() -> frozenset:
    try:
        import yaml  # type: ignore[import]
        cfg = pathlib.Path(__file__).parent.parent.parent / "config" / "nse_holidays.yaml"
        if cfg.exists():
            data = yaml.safe_load(cfg.read_text()) or {}
            return frozenset(
                datetime.date.fromisoformat(d)
                for d in data.get("holidays", [])
            )
    except Exception as exc:
        logger.warning("freshness_router: failed to load nse_holidays.yaml: %s", exc)
    return frozenset()


_NSE_HOLIDAYS_IST: frozenset = _load_nse_holidays()

# ---------------------------------------------------------------------------
# Abnormal-state thresholds (§3.8)
# ---------------------------------------------------------------------------

_MOMENTUM_LOW = 2     # momentum_1d score ≤ 2 → extreme negative move
_MOMENTUM_HIGH = 8    # momentum_1d score ≥ 8 → extreme positive move
_VOLUME_HIGH = 8      # liquidity score ≥ 8 → abnormal volume
_FILING_LOOKBACK_H = 6  # filings/announcements within 6h = "since last sync"


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def is_market_closed() -> bool:
    """Return True when the NSE market is closed.

    Rule: Mon–Fri 09:15–15:30 IST is open, UNLESS the date is an NSE exchange
    holiday listed in config/nse_holidays.yaml. Weekends are always closed.
    """
    now = datetime.datetime.now(tz=_IST)
    if now.weekday() >= 5:  # Saturday=5, Sunday=6
        return True
    if now.date() in _NSE_HOLIDAYS_IST:
        return True
    open_t = now.replace(hour=_MARKET_OPEN_H, minute=_MARKET_OPEN_M, second=0, microsecond=0)
    close_t = now.replace(hour=_MARKET_CLOSE_H, minute=_MARKET_CLOSE_M, second=0, microsecond=0)
    return not (open_t <= now <= close_t)


def has_filing_since_last_sync(ticker: str) -> bool:
    """Return True if a new filing or corporate announcement exists for `ticker`
    within the last _FILING_LOOKBACK_H hours.

    Queries the doc_chunks table (doc_type in filing/announcement/corporate_action).
    Degrades gracefully to False when the DB is unavailable.
    """
    try:
        from services.db.session import SessionLocal
        from services.db.models import DocChunk  # type: ignore[attr-defined]

        # Use IST-aware now() so the cutoff matches NSE/BSE filing timestamps.
        # utcnow() (naive UTC) would be 5h30m behind IST, silently dropping recent filings.
        cutoff = datetime.datetime.now(tz=_IST) - datetime.timedelta(hours=_FILING_LOOKBACK_H)
        db = SessionLocal()
        try:
            row = (
                db.query(DocChunk.chunk_id)
                .filter(
                    DocChunk.ticker == ticker.upper(),
                    DocChunk.doc_type.in_(["filing", "announcement", "corporate_action"]),
                    DocChunk.published_at >= cutoff,
                )
                .limit(1)
                .first()
            )
            return row is not None
        finally:
            db.close()
    except Exception as exc:
        logger.debug("has_filing_since_last_sync(%s): DB unavailable: %s", ticker, exc)
        return False


def abnormal_state(ticker: str) -> bool:
    """Return True when a ticker is in an abnormal state that warrants live-fetch.

    Checks in order:
      1. Momentum 1d signal: extreme score (≤ 2 or ≥ 8) → proxy for intraday move
      2. Liquidity signal:   high score (≥ 8) → proxy for volume surge vs 20-day avg
      3. Recent filing:      has_filing_since_last_sync (any new corporate event)

    Returns False when data is unavailable — safe default keeps calm stocks on
    the fast path.
    """
    try:
        from services.chat.retrieval_dispatcher import _read_signal_rows

        rows = _read_signal_rows([ticker])

        # 1. Momentum 1d — proxy for intraday price move
        for row in rows:
            if row.get("dimension") == "momentum" and row.get("horizon") == "1d":
                score = row.get("score")
                if score is not None and (score <= _MOMENTUM_LOW or score >= _MOMENTUM_HIGH):
                    logger.debug(
                        "abnormal_state(%s): momentum_1d score=%s → ABNORMAL", ticker, score
                    )
                    return True
                break

        # 2. Liquidity — proxy for volume surge
        for row in rows:
            if row.get("dimension") == "liquidity":
                score = row.get("score")
                if score is not None and score >= _VOLUME_HIGH:
                    logger.debug(
                        "abnormal_state(%s): liquidity score=%s → ABNORMAL", ticker, score
                    )
                    return True
                break

    except Exception as exc:
        logger.debug("abnormal_state(%s): signal read failed: %s", ticker, exc)

    # 3. Recent filing (also used off-hours — check after signals)
    return has_filing_since_last_sync(ticker)


# ---------------------------------------------------------------------------
# Public router
# ---------------------------------------------------------------------------

def route_for_freshness(
    intent: Any,
    tickers: list[str],
) -> str:
    """Implement the §3.8 freshness routing rule.

    Args:
        intent: ChatIntent from intent_classifier (.freshness = "FRESH"|"ANALYTICAL").
        tickers: NSE symbols extracted from the query.

    Returns:
        "FAST"       — use signal store + doc store (cached, 2–4s).
        "LIVE_FETCH" — trigger the live-fetch arm (6–10s).
    """
    # 1. Off-hours short-circuit
    if is_market_closed():
        if not any(has_filing_since_last_sync(t) for t in tickers):
            logger.debug(
                "freshness_router: OFF-HOURS + no filing → FAST (tickers=%s)", tickers
            )
            return "FAST"
        logger.debug(
            "freshness_router: OFF-HOURS but filing found → LIVE_FETCH (tickers=%s)", tickers
        )
        return "LIVE_FETCH"

    # 2. Explicit freshness intent — always fetch
    if getattr(intent, "freshness", None) == "FRESH":
        logger.debug(
            "freshness_router: FRESH intent → LIVE_FETCH (tickers=%s)", tickers
        )
        return "LIVE_FETCH"

    # 3. Analytical intent — escalate only on abnormal state
    for t in tickers:
        if abnormal_state(t):
            logger.debug(
                "freshness_router: ANALYTICAL + abnormal_state(%s) → LIVE_FETCH", t
            )
            return "LIVE_FETCH"

    logger.debug("freshness_router: ANALYTICAL + calm → FAST (tickers=%s)", tickers)
    return "FAST"
