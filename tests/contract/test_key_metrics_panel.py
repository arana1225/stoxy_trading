"""Contract: the chat key-metrics block renders tool values VERBATIM.

Generalizes the C1 lesson ("stop routing exact values through LLM prose"): the
high-stakes numbers a user asks for — price, P/E, RSI, ROE, dividend yield — are
extracted directly from the get_symbol_digest tool result and rendered by the UI,
never transcribed by the LLM. This contract locks:

    key_metrics.value == tool.value   (per metric, exact)

plus the safety properties: None metrics are omitted (never invented), and the
block is None when there is no digest to ground it in.
"""
from __future__ import annotations

import pytest

from services.signaling.key_metrics import build_key_metrics

pytestmark = [pytest.mark.contract, pytest.mark.llm_safety]


def _digest_tool_data(symbol="ITC", **overrides):
    digest = {
        "symbol": symbol,
        "coverage_tier": "covered",
        "price_action": {
            "close": 291.9,
            "as_of_date": "2026-06-15",
            "return_1d_pct": 1.35,
        },
        "fundamentals": {
            "pe_ratio": 16.8,
            "roe": 29.3,
            "dividend_yield": None,
            "as_of": "2026-03-31",
            "is_stale_vs_price": True,
            "staleness_note": "Fundamentals last updated 2026-03-31 (~76 days before the latest price).",
        },
        "technical_indicators": {"rsi_14": 47.2},
        "dividends": {"yield_pct": 3.1, "as_of": "2026-06-15"},
    }
    digest.update(overrides)
    return {f"get_symbol_digest:{{\"symbol\": \"{symbol}\"}}": digest}


def _by_key(block):
    return {m["key"]: m for m in block["metrics"]}


def test_values_are_verbatim_from_tool():
    block = build_key_metrics(_digest_tool_data(), "ITC")
    assert block is not None
    m = _by_key(block)
    assert m["price"]["value"] == 291.9
    assert m["change_1d"]["value"] == 1.35
    assert m["pe"]["value"] == 16.8
    assert m["rsi"]["value"] == 47.2
    assert m["roe"]["value"] == 29.3
    assert m["dividend_yield"]["value"] == 3.1     # from dividends.yield_pct


def test_block_carries_symbol_and_freshness():
    block = build_key_metrics(_digest_tool_data(), "ITC")
    assert block["symbol"] == "ITC"
    assert block["as_of"] == "2026-06-15"
    # price metric must carry its own source + as-of (traceability)
    price = _by_key(block)["price"]
    assert price["as_of"] == "2026-06-15"
    assert price["source"]                       # non-empty source label
    assert price["unit"] == "₹"


def test_stale_fundamental_carries_note():
    block = build_key_metrics(_digest_tool_data(), "ITC")
    pe = _by_key(block)["pe"]
    assert pe["as_of"] == "2026-03-31"
    assert pe["note"] and "2026-03-31" in pe["note"]   # freshness honesty


def test_none_metrics_are_omitted_not_invented():
    td = _digest_tool_data()
    digest = next(iter(td.values()))
    digest["fundamentals"]["pe_ratio"] = None
    digest["technical_indicators"]["rsi_14"] = None
    block = build_key_metrics(td, "ITC")
    keys = {m["key"] for m in block["metrics"]}
    assert "pe" not in keys
    assert "rsi" not in keys
    assert "price" in keys   # present ones survive


def test_dividend_yield_falls_back_to_fundamentals():
    td = _digest_tool_data()
    digest = next(iter(td.values()))
    digest["dividends"] = {}                      # dividend block degraded
    digest["fundamentals"]["dividend_yield"] = 2.4
    block = build_key_metrics(td, "ITC")
    assert _by_key(block)["dividend_yield"]["value"] == 2.4


def test_returns_none_without_a_digest():
    # No digest in tool_data → nothing to ground a metrics block in.
    assert build_key_metrics({"get_holdings:{}": {"holdings": []}}, "ITC") is None
    assert build_key_metrics({}, "ITC") is None


def test_matches_the_requested_symbol_among_several():
    td = {}
    td.update(_digest_tool_data("TCS"))
    td.update(_digest_tool_data("ITC"))
    block = build_key_metrics(td, "TCS")
    assert block["symbol"] == "TCS"


def test_no_verdict_or_signal_fields_anywhere():
    block = build_key_metrics(_digest_tool_data(), "ITC")
    forbidden = {"signal", "verdict", "recommendation", "action", "rating", "buy", "sell"}
    for m in block["metrics"]:
        assert forbidden.isdisjoint(m.keys())
