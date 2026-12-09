"""Phase 5 — Portfolio Pulse: snapshot reader + compose context formatter.

Reads the latest user_holdings_snapshot from DB (via sync.get_holdings_for_user)
and packages it into two forms:

  1. pulse dict — used for "last synced at" surface and stale detection
  2. compose context — keyed-by-symbol dict injected into compose_answer (never retrieval)

Structural invariant: portfolio data from this module is ONLY passed to
compose_answer as portfolio_context — never to dispatch_retrieval or any
retrieval-path function.

Public API
----------
    get_portfolio_pulse(user_id: str) -> dict
        Returns:
          {
            "holdings": [{"symbol", "qty", "avg_price", "last_price", "pnl"}, ...],
            "last_synced_at": str | None,   # ISO timestamp or None
            "stale": bool,
          }

    pulse_to_compose_context(pulse: dict) -> dict[str, dict]
        Returns:
          {
            "SYMBOL": {
              "quantity": float,
              "avg_price": float,
              "last_price": float,
              "pnl": float,
              "stale_warning": bool,        # True if pulse.stale
              "last_synced_at": str | None,
            },
            ...
          }
"""
from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger("stoxy.chat.portfolio_pulse")

# Module-level import so tests can patch services.chat.portfolio_pulse.get_holdings_for_user
try:
    from services.portfolio.sync import get_holdings_for_user
except ImportError:
    get_holdings_for_user = None  # type: ignore[assignment]


def get_portfolio_pulse(user_id: str) -> dict:
    """Read the latest holdings snapshot and return a pulse dict.

    Uses get_holdings_for_user which reads cache → DB snapshot → live sync.
    Never calls Kite directly from this function (rate-limit safety).
    """
    import services.chat.portfolio_pulse as _self
    _get_holdings = _self.get_holdings_for_user

    try:
        raw_holdings, as_of, stale = _get_holdings(user_id)
    except Exception as exc:
        logger.warning("portfolio_pulse: get_holdings_for_user failed: %s", exc)
        return {"holdings": [], "last_synced_at": None, "stale": True}

    holdings = [
        {
            "symbol": h.get("symbol", ""),
            "qty": h.get("qty", h.get("quantity", 0)),
            "avg_price": h.get("avg_price", 0.0),
            "last_price": h.get("last_price", h.get("ltp", 0.0)),
            "pnl": h.get("pnl", 0.0),
        }
        for h in raw_holdings
        if h.get("symbol")
    ]

    last_synced_at: Optional[str] = as_of if raw_holdings else None

    return {
        "holdings": holdings,
        "last_synced_at": last_synced_at,
        "stale": stale,
    }


def pulse_to_compose_context(pulse: dict) -> dict[str, Any]:
    """Convert a pulse dict to the portfolio_context format expected by compose_answer.

    Returns a dict keyed by symbol. Empty when pulse has no holdings.
    """
    holdings = pulse.get("holdings", [])
    if not holdings:
        return {}

    stale = pulse.get("stale", False)
    last_synced_at = pulse.get("last_synced_at")

    ctx: dict[str, Any] = {}
    for h in holdings:
        symbol = h.get("symbol", "")
        if not symbol:
            continue
        ctx[symbol] = {
            "quantity": h.get("qty", 0),
            "avg_price": h.get("avg_price", 0.0),
            "last_price": h.get("last_price", 0.0),
            "pnl": h.get("pnl", 0.0),
            "stale_warning": stale,
            "last_synced_at": last_synced_at,
        }

    return ctx
