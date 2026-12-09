"""_read_latest_snapshot degrades to empty when the holdings table is absent.

INV-MONEY-008 requires the portfolio overview to degrade gracefully rather than
raise. _read_latest_snapshot documents a ([], "") fallback, but an un-migrated
or freshly created database (no user_holdings_snapshot table) raised
sqlite3.OperationalError, which propagated out of /portfolio/overview as a 500.
A clean clone before `python -m storage.migrations.runner` hits exactly this.
"""
from __future__ import annotations

import sqlite3

import pytest

import services.portfolio.sync as sync


pytestmark = [pytest.mark.money, pytest.mark.invariant]


def test_read_latest_snapshot_returns_empty_when_table_missing(tmp_path, monkeypatch):
    empty_db = tmp_path / "empty.db"
    sqlite3.connect(empty_db).close()  # a real DB with no tables at all

    def _conn():
        con = sqlite3.connect(empty_db)
        con.row_factory = sqlite3.Row
        return con

    monkeypatch.setattr(sync, "_db_conn", _conn)

    rows, snapshot_at = sync._read_latest_snapshot("dev-user-local")
    assert rows == []
    assert snapshot_at == ""
