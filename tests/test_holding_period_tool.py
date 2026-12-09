"""get_holding_period is exposed as an LLM tool and routed through dispatch.

Z20: the chat must be able to answer "if I sell MPL, STCL or LTCL?" from held
trade data. That requires the holding-period computation to be a callable tool the
orchestrator can invoke, registered with a schema and wired into dispatch with the
same user_id-binding security as every other tool.
"""
from __future__ import annotations

import pytest


def test_get_holding_period_is_a_registered_tool_definition():
    from services.llm.tool_catalog import TOOL_DEFINITIONS

    names = {t["name"] for t in TOOL_DEFINITIONS}
    assert "get_holding_period" in names

    spec = next(t for t in TOOL_DEFINITIONS if t["name"] == "get_holding_period")
    # symbol is the one required input.
    assert "symbol" in spec["input_schema"]["properties"]
    assert spec["input_schema"]["required"] == ["symbol"]
    # Description must frame it as data, not a sell verdict (SEBI).
    assert "STCG" in spec["description"] or "short-term" in spec["description"].lower()


def test_dispatch_routes_get_holding_period_to_service(monkeypatch):
    import services.llm.tool_catalog as tc

    captured = {}

    def _fake(user_id, symbol, today=None):
        captured["user_id"] = user_id
        captured["symbol"] = symbol
        return {"status": "ok", "symbol": symbol, "term_if_sold_today": "short"}

    monkeypatch.setattr(tc, "compute_open_lot_holding", _fake)

    result = tc.dispatch_tool("get_holding_period", {"symbol": "MPL"}, user_id="u1")
    assert result["status"] == "ok"
    assert captured["user_id"] == "u1"
    assert captured["symbol"] == "MPL"


def test_dispatch_strips_llm_supplied_user_id(monkeypatch):
    """A prompt-injection that smuggles user_id in tool_input must be ignored."""
    import services.llm.tool_catalog as tc

    captured = {}

    def _fake(user_id, symbol, today=None):
        captured["user_id"] = user_id
        return {"status": "ok", "symbol": symbol}

    monkeypatch.setattr(tc, "compute_open_lot_holding", _fake)

    tc.dispatch_tool(
        "get_holding_period",
        {"symbol": "MPL", "user_id": "attacker"},
        user_id="real-user",
    )
    assert captured["user_id"] == "real-user"


def test_tool_wrapper_degrades_to_structured_error(monkeypatch):
    import services.llm.tool_catalog as tc

    def _boom(user_id, symbol, today=None):
        raise RuntimeError("db down")

    monkeypatch.setattr(tc, "compute_open_lot_holding", _boom)

    result = tc._tool_get_holding_period(user_id="u1", symbol="MPL")
    assert result["status"] in {"not_available", "error"}
