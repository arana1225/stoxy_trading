"""
Strategy Signals Panel — deterministic, polarity-locked.

Extracts structured strategy signals for a symbol from the tool_data dict
(populated by the orchestrator's _handler during the LLM tool-calling loop)
WITHOUT any LLM paraphrase. Signal direction is never editorialised: the
signal + verbatim reason from the tool are the canonical output.

This is the DURABLE fix for the polarity-inversion bug (2026-06-13):
the LLM called a SELL stock a "top performer" because it paraphrased
structured signals into prose. This module bypasses LLM interpretation
entirely — the frontend renders signal/reason directly.

Public API
----------
    build_strategy_signals_panel(symbol, tool_data) -> list[SignalEntry] | None
    strategy_signals_to_dict(entries) -> list[dict]

SignalEntry fields
------------------
    strategy_key   : str   — canonical key, e.g. "nifty_momentum"
    strategy_label : str   — human name, e.g. "Momentum (Large-caps)"
    strategy_desc  : str   — one plain-English sentence about what condition is watched
    signal         : str   — "BUY" | "SELL" | "HOLD" | "WATCH"
    reason         : str   — verbatim from tool, e.g. "Low-momentum: 12m return -27.1%"
    is_positive    : bool  — True for BUY/top-ranked, False for SELL/bottom-ranked, None for HOLD
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("stoxy.signaling.strategy_panel")

# ---------------------------------------------------------------------------
# Strategy metadata — human labels and descriptions
# ---------------------------------------------------------------------------

_STRATEGY_META: dict[str, dict] = {
    "nifty_momentum": {
        "label": "Momentum (Large-caps)",
        "desc": "Ranks NSE large-caps by 12-month price trend — stocks with the strongest upward trend score well.",
    },
    "mean_reversion": {
        "label": "Oversold Bounce",
        "desc": "Watches for stocks that have fallen sharply in the short term — an extreme drop sometimes precedes a bounce.",
    },
    "quality_low_vol": {
        "label": "Quality & Low Volatility",
        "desc": "Favours profitable companies with low debt and calm price behaviour.",
    },
    "sector_rotation": {
        "label": "Sector Rotation",
        "desc": "Tracks which sectors are gaining relative strength versus the broader market.",
    },
    "pre_earnings_drift": {
        "label": "Earnings Run-up",
        "desc": "Looks for stocks that historically drift upward in the days before an earnings announcement.",
    },
}

# Signals that are unambiguously positive / negative for UI badge colouring.
# HOLD and WATCH are neutral — render without a colour bias.
_POSITIVE_SIGNALS = {"BUY", "LONG", "BULLISH"}
_NEGATIVE_SIGNALS = {"SELL", "SHORT", "BEARISH"}


@dataclass
class SignalEntry:
    strategy_key: str
    strategy_label: str
    strategy_desc: str
    signal: str          # normalised: BUY | SELL | HOLD | WATCH
    reason: str          # verbatim from tool
    is_positive: Optional[bool]  # True=positive, False=negative, None=neutral

    def to_dict(self) -> dict:
        return {
            "strategy_key": self.strategy_key,
            "strategy_label": self.strategy_label,
            "strategy_desc": self.strategy_desc,
            "signal": self.signal,
            "reason": self.reason,
            "is_positive": self.is_positive,
        }


def _normalise_signal(raw: str) -> str:
    s = str(raw or "").upper().strip()
    if s in _POSITIVE_SIGNALS:
        return "BUY"
    if s in _NEGATIVE_SIGNALS:
        return "SELL"
    if s in ("HOLD", "NEUTRAL"):
        return "HOLD"
    if s in ("WATCH",):
        return "WATCH"
    return s or "HOLD"


def _extract_from_block(block: dict, symbol: str) -> Optional[SignalEntry]:
    """Extract a SignalEntry for symbol from one strategy block."""
    strategy_key = str(block.get("strategy", "")).strip()
    if not strategy_key:
        return None

    signals = block.get("signals") or []
    sym_upper = symbol.upper()
    match = None
    for sig in signals:
        if str(sig.get("symbol", "")).upper() == sym_upper:
            match = sig
            break
    if match is None:
        return None

    raw_signal = str(match.get("signal", "")).upper()
    if not raw_signal:
        return None

    reason = str(match.get("reason") or "").strip()
    meta = _STRATEGY_META.get(strategy_key, {})
    label = meta.get("label") or strategy_key.replace("_", " ").title()
    desc = meta.get("desc") or ""

    normalised = _normalise_signal(raw_signal)
    if normalised in ("BUY",):
        is_positive: Optional[bool] = True
    elif normalised in ("SELL",):
        is_positive = False
    else:
        is_positive = None

    return SignalEntry(
        strategy_key=strategy_key,
        strategy_label=label,
        strategy_desc=desc,
        signal=normalised,
        reason=reason,
        is_positive=is_positive,
    )


def _find_strategy_blocks(tool_data: dict) -> list[dict]:
    """Locate all strategy blocks across every tool_data value.

    The tool result shape can be:
      {"signals": [{strategy, signals: [...]}, ...]}   (get_strategy_signals multi)
    or a direct list [{strategy, signals: [...]}, ...]
    """
    all_blocks: list[dict] = []
    for val in tool_data.values():
        if isinstance(val, dict) and "signals" in val:
            inner = val["signals"]
            if isinstance(inner, list):
                for item in inner:
                    if isinstance(item, dict) and "strategy" in item:
                        all_blocks.append(item)
                    elif isinstance(item, dict) and "signals" in item:
                        # nested: {"signals": [signal_row, ...]}
                        pass
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, dict) and "strategy" in item:
                    all_blocks.append(item)
    return all_blocks


def build_strategy_signals_panel(
    symbol: str,
    tool_data: dict,
) -> Optional[list[SignalEntry]]:
    """
    Extract strategy signals for `symbol` from the orchestrator's tool_data.

    Returns None if no strategy tool was called.
    Returns [] if the tool was called but had no signals for this symbol.
    Returns a list of SignalEntry (one per strategy that has a signal) otherwise.

    Never raises — all errors are logged and return None.
    """
    if not symbol or not tool_data:
        return None
    try:
        blocks = _find_strategy_blocks(tool_data)
        if not blocks:
            return None
        entries: list[SignalEntry] = []
        for block in blocks:
            entry = _extract_from_block(block, symbol)
            if entry is not None:
                entries.append(entry)
        return entries
    except Exception as exc:
        logger.debug("build_strategy_signals_panel failed for %s: %s", symbol, exc)
        return None


def strategy_signals_to_dict(entries: list[SignalEntry]) -> list[dict]:
    return [e.to_dict() for e in entries]
