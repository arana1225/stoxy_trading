"""Contract: a structured panel must render tool values VERBATIM — never drift.

This is the generalized lesson from C1 (the strategy-signal inversion). The chat
renders strategy signals from a server-built panel, not LLM prose, precisely so
the value cannot be transcribed or inverted. This contract locks the invariant
the suggestion calls out:

    panel.field == tool.field   (signal + reason, verbatim)

A one-line guard that catches both a polarity flip (BUY rendered for a SELL) and
a transcription drift (reason text altered), at the panel boundary, with no LLM
in the loop.
"""
from __future__ import annotations

import pytest

from services.signaling.strategy_signals_panel import (
    build_strategy_signals_panel,
    strategy_signals_to_dict,
    _normalise_signal,
)

pytestmark = [pytest.mark.contract, pytest.mark.llm_safety]


def _tool_data(signals_by_strategy: dict, symbol: str = "RELIANCE") -> dict:
    """Shape the orchestrator tool_data: {get_strategy_signals: {signals: [blocks]}}."""
    blocks = []
    for strategy, (signal, reason) in signals_by_strategy.items():
        blocks.append({
            "strategy": strategy,
            "signals": [{"symbol": symbol, "signal": signal, "reason": reason}],
        })
    return {"get_strategy_signals:{}": {"signals": blocks}}


def test_panel_signal_and_reason_match_tool_verbatim():
    src = {
        "nifty_momentum": ("SELL", "Low-momentum: 12m return -27.1%"),
        "quality_low_vol": ("BUY", "ROE 22.4%, vol in bottom quartile"),
        "mean_reversion": ("HOLD", "RSI 51, no edge"),
    }
    entries = build_strategy_signals_panel("RELIANCE", _tool_data(src))
    assert entries is not None
    by_key = {e.strategy_key: e for e in entries}

    for strategy, (signal, reason) in src.items():
        e = by_key[strategy]
        # signal == normalised tool signal (no inversion)
        assert e.signal == _normalise_signal(signal)
        # reason == tool reason, character-for-character (no transcription drift)
        assert e.reason == reason


def test_panel_dict_preserves_fields_exactly():
    src = {"nifty_momentum": ("SELL", "Low-momentum: 12m return -34.2%")}
    entries = build_strategy_signals_panel("RELIANCE", _tool_data(src))
    rows = strategy_signals_to_dict(entries)
    row = next(r for r in rows if r["strategy_key"] == "nifty_momentum")
    assert row["signal"] == "SELL"
    assert row["reason"] == "Low-momentum: 12m return -34.2%"


def test_panel_never_invents_a_signal_not_in_tool():
    # The panel's (signal, reason) pairs must be a subset of what the tool emitted.
    src = {
        "nifty_momentum": ("SELL", "Low-momentum: 12m return -27.1%"),
        "quality_low_vol": ("BUY", "Quality factor strong"),
    }
    entries = build_strategy_signals_panel("RELIANCE", _tool_data(src))
    tool_pairs = {(_normalise_signal(s), r) for s, r in src.values()}
    panel_pairs = {(e.signal, e.reason) for e in entries}
    assert panel_pairs <= tool_pairs


def test_panel_numbers_in_reason_are_not_altered():
    # The exact number that C1 worried about ("22.4 -> 24.2") must survive verbatim.
    src = {"quality_low_vol": ("BUY", "ROE 22.4%")}
    entries = build_strategy_signals_panel("RELIANCE", _tool_data(src))
    assert entries[0].reason == "ROE 22.4%"
    assert "24.2" not in entries[0].reason
