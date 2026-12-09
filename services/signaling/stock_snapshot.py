"""
Stock Snapshot synthesizer — assembles the Tailwinds / Headwinds card payload.

Pulls the existing digest + strategy signals (+ Pro+ ML prediction), runs the
LLM-free classifier in snapshot_rules, and returns a StockSnapshot. Degrades to
None whenever there isn't enough data — the card is simply not rendered. Never
raises into the chat path.
"""

from __future__ import annotations

import logging
from typing import Optional

from services.digest.symbol_digest import build_symbol_digest
from services.strategies.runner import get_all_strategy_signals
from services.signaling.snapshot_rules import (
    StockSnapshot,
    _PROPLUS,
    build_synthesis,
    classify_all,
)

logger = logging.getLogger("stoxy.signaling.stock_snapshot")


def _maybe_prediction(symbol: str, tier: str) -> Optional[dict]:
    """Only fetch an ML prediction for Pro+ users; never raise."""
    if (tier or "").lower() not in _PROPLUS:
        return None
    try:
        from stocks.models.predict_xgboost import predict_xgboost_core
        core = predict_xgboost_core(symbol.upper())
        horizons = (core or {}).get("horizons", {}) or {}
        return horizons.get(5) or horizons.get("5")
    except Exception as exc:  # noqa: BLE001 — never break the card
        logger.debug("snapshot prediction failed for %s: %s", symbol, exc)
        return None


def build_stock_snapshot(symbol: str, tier: str = "free") -> Optional[StockSnapshot]:
    sym = (symbol or "").upper()
    if not sym:
        return None
    try:
        digest = build_symbol_digest(sym)
    except Exception as exc:  # noqa: BLE001
        logger.debug("snapshot digest failed for %s: %s", sym, exc)
        return None

    if not isinstance(digest, dict) or digest.get("error") or "price_action" not in digest:
        return None

    try:
        blocks = get_all_strategy_signals(symbols=[sym])
    except Exception as exc:  # noqa: BLE001
        logger.debug("snapshot strategies failed for %s: %s", sym, exc)
        blocks = []

    prediction = _maybe_prediction(sym, tier)

    facts = classify_all(digest, blocks, sym, prediction=prediction, tier=tier)
    if not facts:
        return None

    tailwinds = [f for f in facts if f.direction == "favor"]
    headwinds = [f for f in facts if f.direction == "against"]
    watch = [f for f in facts if f.direction == "watch"]

    as_of = str(digest.get("price_action", {}).get("as_of_date") or "")
    snap = StockSnapshot(
        symbol=sym,
        as_of=as_of,
        synced_at=f"NSE close · {as_of}" if as_of else "latest NSE close",
        tailwinds=tailwinds,
        headwinds=headwinds,
        watch=watch,
        synthesis=build_synthesis(tailwinds, headwinds),
    )
    return snap
