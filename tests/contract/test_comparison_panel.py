"""Contract: the multi-symbol comparison panel (B04).

Closes the benchmark's flagship miss — "compare TCS/INFY/HCL" returned
"unable to retrieve" because the LLM had to fan out get_symbol_digest across
several agentic rounds and abandoned when one degraded. The fix is a
deterministic, server-side comparison built once and rendered VERBATIM by the
UI (never transcribed by the LLM).

This contract locks the *pure assembly* layer (no disk I/O):

    comparison.value == source.value           (per symbol, per metric, exact)
    per-metric 'best' = factual extremum        (lowest P/E, highest ROE)

plus the safety properties: no aggregate verdict/winner, no buy/sell field,
None values are kept as None (never invented), and price/1d-change carry no
'better' direction.
"""
from __future__ import annotations

import pytest

from services.signaling.comparison import (
    assemble_comparison,
    comparison_panel_from_tool_data,
)

pytestmark = [pytest.mark.contract, pytest.mark.llm_safety]


def _per_symbol():
    return [
        {
            "symbol": "TCS",
            "sector": "Technology",
            "as_of": "2026-06-15",
            "values": {"close": 3450.0, "change_1d": 0.8, "pe": 14.7,
                       "roe": 51.8, "net_margin": 18.4, "debt_equity": 0.11},
        },
        {
            "symbol": "INFY",
            "sector": "Technology",
            "as_of": "2026-06-15",
            "values": {"close": 1580.0, "change_1d": -0.4, "pe": 23.1,
                       "roe": 31.2, "net_margin": 16.9, "debt_equity": 0.09},
        },
        {
            "symbol": "HCLTECH",
            "sector": "Technology",
            "as_of": "2026-06-15",
            "values": {"close": 1490.0, "change_1d": 0.2, "pe": 26.4,
                       "roe": 23.5, "net_margin": 14.1, "debt_equity": 0.08},
        },
    ]


def _metric(block, key):
    return next(m for m in block["metrics"] if m["key"] == key)


def test_values_are_verbatim_per_symbol():
    block = assemble_comparison(_per_symbol())
    assert block is not None
    pe = _metric(block, "pe")
    assert pe["values"]["TCS"] == 14.7
    assert pe["values"]["INFY"] == 23.1
    assert pe["values"]["HCLTECH"] == 26.4


def test_best_is_factual_extremum_per_metric():
    block = assemble_comparison(_per_symbol())
    # P/E: lower is better → TCS (14.7)
    assert _metric(block, "pe")["best"] == "TCS"
    # ROE: higher is better → TCS (51.8)
    assert _metric(block, "roe")["best"] == "TCS"
    # Net margin: higher is better → TCS (18.4)
    assert _metric(block, "net_margin")["best"] == "TCS"
    # Debt/Equity: lower is better → HCLTECH (0.08)
    assert _metric(block, "debt_equity")["best"] == "HCLTECH"


def test_price_and_change_have_no_better_direction():
    block = assemble_comparison(_per_symbol())
    assert _metric(block, "close")["best"] is None
    assert _metric(block, "change_1d")["best"] is None


def test_symbols_listed_in_order():
    block = assemble_comparison(_per_symbol())
    assert block["symbols"] == ["TCS", "INFY", "HCLTECH"]


def test_none_value_kept_and_excluded_from_best():
    rows = _per_symbol()
    rows[0]["values"]["pe"] = None      # TCS P/E missing
    block = assemble_comparison(rows)
    pe = _metric(block, "pe")
    assert pe["values"]["TCS"] is None              # kept, not invented
    assert pe["best"] == "INFY"                     # best among present (23.1 < 26.4)


def test_metric_dropped_when_no_symbol_has_it():
    rows = _per_symbol()
    for r in rows:
        r["values"]["net_margin"] = None
    block = assemble_comparison(rows)
    keys = {m["key"] for m in block["metrics"]}
    assert "net_margin" not in keys                  # empty metric row omitted
    assert "pe" in keys


def test_returns_none_below_two_symbols():
    assert assemble_comparison(_per_symbol()[:1]) is None
    assert assemble_comparison([]) is None


def test_no_aggregate_verdict_or_buy_sell_fields():
    block = assemble_comparison(_per_symbol())
    # No top-level overall winner / verdict.
    forbidden_top = {"winner", "verdict", "recommendation", "overall_best",
                     "rating", "buy", "sell", "action"}
    assert forbidden_top.isdisjoint(block.keys())
    # No per-metric verdict fields either.
    for m in block["metrics"]:
        assert {"verdict", "recommendation", "buy", "sell", "action"}.isdisjoint(m.keys())


# --- panel extraction from tool_data (the deterministic render path) ---------

def test_panel_extracted_from_compare_symbols_tool_result():
    comp = assemble_comparison(_per_symbol())
    tool_data = {'compare_symbols:{"symbols": ["TCS", "INFY", "HCLTECH"]}': comp}
    panel = comparison_panel_from_tool_data(tool_data)
    assert panel is not None
    assert panel["symbols"] == ["TCS", "INFY", "HCLTECH"]


def test_panel_none_without_a_comparison():
    assert comparison_panel_from_tool_data({}) is None
    assert comparison_panel_from_tool_data({"get_holdings:{}": {"holdings": []}}) is None


def test_dispatch_compare_symbols_returns_table():
    # End-to-end through the tool dispatcher on real covered names.
    from services.llm.tool_catalog import dispatch_tool
    result = dispatch_tool(
        "compare_symbols", {"symbols": ["TCS", "INFY"]}, user_id="dev-user-local"
    )
    assert result["symbols"] == ["TCS", "INFY"]
    pe = next(m for m in result["metrics"] if m["key"] == "pe")
    # TCS has usable inputs, so a real multiple is published.
    assert pe["values"]["TCS"] is not None
    # INFY must be present as a key but may legitimately be None: its fund_eps is
    # unit-inconsistent upstream (0.18-0.77 vs TCS's 29-136), which derives an
    # absurd ~4632x. The plausibility guard in _fundamentals suppresses that, and
    # a withheld valuation is the correct output for bad input data — asserting
    # not-None here would force the guard off and publish a wrong number.
    assert "INFY" in pe["values"]
    # Every published value, whichever symbol, must be a sane equity multiple.
    for sym, val in pe["values"].items():
        assert val is None or 1 <= val <= 250, f"{sym} P/E implausible: {val}"
