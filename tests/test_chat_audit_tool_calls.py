"""Audit-log telemetry: the tool_calls field on chat_audit_log.

Purpose: make the wrong-tool / tool-call-explosion rate measurable from the SEBI
audit trail (today it records router_intent + guard_actions but NOT which tools a
turn called). These tests pin three things:

  1. tool_calls persist as a compact [{name, input}] list — result_preview is
     deliberately dropped (it can contain portfolio values / output).
  2. Backward compatible: callers that pass no tool_calls store "[]".
  3. Additive migration: a pre-existing chat_audit_log table (created before the
     column existed) gets the column added idempotently — no crash, old rows intact.
"""
from __future__ import annotations

import json
import sqlite3

import services.assistant.orchestrator as orch


def _rows(db_path):
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        return con.execute("SELECT * FROM chat_audit_log").fetchall()
    finally:
        con.close()


def test_audit_log_persists_tool_call_names_and_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(orch, "_AUDIT_SQLITE_PATH", tmp_path / "audit.db")
    orch._write_audit_log(
        session_id="s1", user_id="u1", message_index=0, model_id="m",
        router_intent="fundamentals_query", sources_consulted=[], citations=[],
        guard_actions=[], factor_scores=None, is_advice_check=0,
        response_text="hi",
        tool_calls=[
            # result_preview is sensitive (holdings values etc.) — must NOT persist.
            {"name": "get_symbol_digest", "input": {"symbol": "TCS"},
             "result_preview": "close=3900 pnl=+1.2L"},
        ],
    )
    rows = _rows(tmp_path / "audit.db")
    assert len(rows) == 1
    tc = json.loads(rows[0]["tool_calls"])
    assert tc == [{"name": "get_symbol_digest", "input": {"symbol": "TCS"}}]


def test_audit_log_defaults_to_empty_when_no_tool_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(orch, "_AUDIT_SQLITE_PATH", tmp_path / "audit.db")
    orch._write_audit_log(
        session_id="s1", user_id="u1", message_index=0, model_id="m",
        router_intent=None, sources_consulted=[], citations=[],
        guard_actions=["disambiguation_short_circuit"], factor_scores=None,
        is_advice_check=0, response_text="which one?",
    )
    rows = _rows(tmp_path / "audit.db")
    assert len(rows) == 1
    assert json.loads(rows[0]["tool_calls"]) == []


def test_audit_log_persists_dup_tool_calls(tmp_path, monkeypatch):
    """dup_tool_calls (suppressed duplicate attempts) persist as compact [{name, input}]."""
    monkeypatch.setattr(orch, "_AUDIT_SQLITE_PATH", tmp_path / "audit.db")
    orch._write_audit_log(
        session_id="s1", user_id="u1", message_index=0, model_id="m",
        router_intent="general", sources_consulted=[], citations=[],
        guard_actions=[], factor_scores=None, is_advice_check=0,
        response_text="hi",
        tool_calls=[{"name": "get_regime", "input": {"symbol": "TCS"}}],
        dup_tool_calls=[
            {"name": "get_regime", "input": {"symbol": "TCS"}, "result_preview": "SENSITIVE"},
        ],
    )
    rows = _rows(tmp_path / "audit.db")
    assert len(rows) == 1
    dups = json.loads(rows[0]["dup_tool_calls"])
    assert dups == [{"name": "get_regime", "input": {"symbol": "TCS"}}]


def test_duplicate_tool_call_recorded_in_audit(monkeypatch):
    """An identical tool call within a turn is deduped AND recorded in dup_tool_calls.

    Drives run_chat with a complete_with_tools that invokes the handler twice with
    the SAME (name, args); the orchestrator must execute it once (tool_calls) and
    record the suppressed repeat (dup_tool_calls). Verified at the _write_audit_log
    boundary so we don't touch the real DB.
    """
    from unittest.mock import MagicMock, patch
    from services.assistant import orchestrator

    def _fake_cwt(*args, **kwargs):
        handler = kwargs["tool_handler"]
        handler("get_regime", {"symbol": "TCS"})   # first → executed
        handler("get_regime", {"symbol": "TCS"})   # identical → deduped + recorded
        return "Regime summary."

    audit_mock = MagicMock()
    with (
        patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "general")),
        patch.object(orchestrator, "_persist_session", return_value=None),
        patch.object(orchestrator, "_write_audit_log", audit_mock),
        patch.object(orchestrator, "_check_feature_flag", return_value=False),
        patch("services.llm.claude_provider.complete_with_tools", side_effect=_fake_cwt),
        patch("services.llm.output_guard.guard", side_effect=lambda r, *a, **kw: r),
        patch("services.llm.tool_catalog.dispatch_tool", return_value={"regime": "calm"}),
    ):
        orchestrator.run_chat("u1", [{"role": "user", "content": "TCS regime?"}])

    kw = audit_mock.call_args.kwargs
    names = [c["name"] for c in kw["tool_calls"]]
    dup_names = [c["name"] for c in kw["dup_tool_calls"]]
    assert names == ["get_regime"], f"distinct calls wrong: {names}"
    assert dup_names == ["get_regime"], f"suppressed duplicate not recorded: {dup_names}"


def test_distinct_arg_calls_are_not_counted_as_duplicates(monkeypatch):
    """Same tool, DIFFERENT args = two distinct calls, NOT a duplicate (no false positive)."""
    from unittest.mock import MagicMock, patch
    from services.assistant import orchestrator

    def _fake_cwt(*args, **kwargs):
        handler = kwargs["tool_handler"]
        handler("get_regime", {"symbol": "TCS"})
        handler("get_regime", {"symbol": "INFY"})   # different args → not a dup
        return "ok"

    audit_mock = MagicMock()
    with (
        patch.object(orchestrator, "_build_retrieval_context", return_value=("", [], "general")),
        patch.object(orchestrator, "_persist_session", return_value=None),
        patch.object(orchestrator, "_write_audit_log", audit_mock),
        patch.object(orchestrator, "_check_feature_flag", return_value=False),
        patch("services.llm.claude_provider.complete_with_tools", side_effect=_fake_cwt),
        patch("services.llm.output_guard.guard", side_effect=lambda r, *a, **kw: r),
        patch("services.llm.tool_catalog.dispatch_tool", return_value={"regime": "calm"}),
    ):
        orchestrator.run_chat("u1", [{"role": "user", "content": "TCS vs INFY regime?"}])

    kw = audit_mock.call_args.kwargs
    assert len(kw["tool_calls"]) == 2, "both distinct-arg calls should execute"
    assert kw["dup_tool_calls"] == [], "distinct-arg calls must not be flagged as duplicates"


def test_audit_log_adds_column_to_preexisting_table(tmp_path, monkeypatch):
    db = tmp_path / "audit.db"
    # Simulate the OLD schema (no tool_calls column) + an existing row.
    con = sqlite3.connect(str(db))
    con.execute(
        """
        CREATE TABLE chat_audit_log (
            id TEXT PRIMARY KEY, session_id TEXT NOT NULL, user_id TEXT NOT NULL,
            message_index INTEGER NOT NULL, model_id TEXT NOT NULL, router_intent TEXT,
            sources_consulted TEXT, citations TEXT, guard_actions TEXT, factor_scores TEXT,
            is_advice_check INTEGER, response_sha256 TEXT NOT NULL, created_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        "INSERT INTO chat_audit_log "
        "(id, session_id, user_id, message_index, model_id, response_sha256, created_at) "
        "VALUES ('old', 's0', 'u0', 0, 'm', 'sha', '2026-01-01T00:00:00Z')"
    )
    con.commit()
    con.close()

    monkeypatch.setattr(orch, "_AUDIT_SQLITE_PATH", db)
    # Must not raise; must ALTER ADD COLUMN (both new cols) then insert populated.
    orch._write_audit_log(
        session_id="s1", user_id="u1", message_index=0, model_id="m",
        router_intent="portfolio_query", sources_consulted=[], citations=[],
        guard_actions=[], factor_scores=None, is_advice_check=0,
        response_text="hi",
        tool_calls=[{"name": "get_holdings", "input": {}}],
        dup_tool_calls=[{"name": "get_holdings", "input": {}}],
    )

    rows = _rows(db)
    keys = rows[0].keys()
    assert "tool_calls" in keys, "tool_calls column was not added to the pre-existing table"
    assert "dup_tool_calls" in keys, "dup_tool_calls column was not added"
    by_sid = {r["session_id"]: r for r in rows}
    assert json.loads(by_sid["s1"]["tool_calls"]) == [{"name": "get_holdings", "input": {}}]
    assert json.loads(by_sid["s1"]["dup_tool_calls"]) == [{"name": "get_holdings", "input": {}}]
    assert by_sid["s0"]["tool_calls"] is None  # old row untouched (NULL for new columns)
    assert by_sid["s0"]["dup_tool_calls"] is None
