"""
Contract: chat strategy-signal panel must agree with the authoritative
full-universe strategy engine.

Root cause this locks (2026-06-17):
  Cross-sectional strategies (e.g. nifty_momentum) assign BUY/SELL by *relative*
  rank within the supplied universe. The chat tool used to run them over a
  single-symbol universe (`symbols=[symbol]`), which degenerates the ranking:
  a 1-stock universe always puts that stock in the "top decile" → BUY, even when
  the stock is a clear faller. Meanwhile `GET /strategies/{name}` ranks the FULL
  universe and correctly returns SELL. The panel rendered the bogus BUY verbatim.

The fix: the chat tool ranks the FULL universe, then filters to the requested
symbol — so the panel signal == the full-universe engine signal.
"""

from unittest.mock import patch

import numpy as np
import pandas as pd

from services.strategies.nifty_momentum import NiftyMomentumStrategy
from services.signaling.strategy_signals_panel import build_strategy_signals_panel


def _price_df(total_return_pct: float, n: int = 300) -> pd.DataFrame:
    """Synthetic monotonic price series with the given ~12m total return."""
    start = 100.0
    end = start * (1.0 + total_return_pct / 100.0)
    close = np.linspace(start, end, n)
    dates = pd.date_range("2025-01-01", periods=n, freq="D")
    return pd.DataFrame({"date": dates, "close": close})


# --- Root cause documentation: the degenerate single-symbol ranking ---------

def test_momentum_single_symbol_universe_is_degenerate():
    """A faller ranked alone wrongly becomes 'top decile' BUY — the bug."""
    faller = {"RELIANCE": _price_df(-7.1)}
    out = NiftyMomentumStrategy().signals(faller)
    sig = next(s for s in out if s["symbol"] == "RELIANCE")
    # This documents the broken behavior we must never expose to users.
    assert sig["signal"] == "BUY"  # degenerate: top of a 1-stock universe


def test_momentum_full_universe_ranks_faller_as_sell():
    """In a realistic universe the faller correctly lands in the bottom decile."""
    universe = {f"WIN{i}": _price_df(20.0 + i) for i in range(8)}
    universe["RELIANCE"] = _price_df(-7.1)
    out = NiftyMomentumStrategy().signals(universe)
    sig = next(s for s in out if s["symbol"] == "RELIANCE")
    assert sig["signal"] == "SELL"
    assert "Low-momentum" in sig["reason"]


# --- The contract: tool must use the full universe, panel must match it -----

def _fake_engine(symbols=None, **kwargs):
    """Fake that mimics the degeneration: filtered universe → BUY, full → SELL."""
    if symbols:  # caller wrongly filtered the universe before ranking
        sig = {"symbol": "RELIANCE", "signal": "BUY",
               "reason": "Top-momentum: 12m return -7.1%", "raw_momentum_pct": -7.1}
    else:        # full-universe ranking — the authoritative answer
        sig = {"symbol": "RELIANCE", "signal": "SELL",
               "reason": "Low-momentum: 12m return -7.1%", "raw_momentum_pct": -7.1}
    return [{"strategy": "nifty_momentum", "metadata": {}, "signals": [sig], "symbol_count": 1}]


def test_chat_tool_ranks_full_universe_not_filtered():
    from services.llm import tool_catalog

    with patch("services.strategies.runner.get_all_strategy_signals", side_effect=_fake_engine):
        result = tool_catalog._tool_get_strategy_signals("user-1", "RELIANCE")

    blocks = result["signals"]
    mom = next(b for b in blocks if b["strategy"] == "nifty_momentum")
    rel = next(s for s in mom["signals"] if s["symbol"] == "RELIANCE")
    # Must reflect the FULL-universe ranking, not the degenerate filtered one.
    assert rel["signal"] == "SELL"


def test_panel_signal_matches_engine_and_is_positive_consistent():
    """End-to-end: panel.signal == full-universe engine signal; is_positive correct."""
    from services.llm import tool_catalog

    with patch("services.strategies.runner.get_all_strategy_signals", side_effect=_fake_engine):
        tool_data = {"get_strategy_signals": tool_catalog._tool_get_strategy_signals("u", "RELIANCE")}

    entries = build_strategy_signals_panel("RELIANCE", tool_data)
    mom = next(e for e in entries if e.strategy_key == "nifty_momentum")
    assert mom.signal == "SELL"
    assert mom.is_positive is False  # is_positive == (signal == "BUY")
