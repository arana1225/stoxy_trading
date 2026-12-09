"""Part 2 Stage C — search_concall is a registered, dispatchable tool."""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_search_concall_in_tool_definitions():
    from services.llm.tool_catalog import TOOL_DEFINITIONS
    names = {t["name"] for t in TOOL_DEFINITIONS}
    assert "search_concall" in names
    tool = next(t for t in TOOL_DEFINITIONS if t["name"] == "search_concall")
    assert "symbol" in tool["input_schema"]["properties"]
    assert tool["input_schema"]["required"] == ["symbol"]


def test_dispatch_search_concall_strips_user_id_and_returns_shape():
    from services.llm.tool_catalog import dispatch_tool
    out = dispatch_tool("search_concall", {"symbol": "TCS", "query": "margin"}, user_id="u1")
    assert "chunks" in out and "count" in out
    assert isinstance(out["chunks"], list)
