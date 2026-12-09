"""V5 — daily health-score snapshots + trend. Written test-first (TDD).

Opportunistic capture (one row per user per day) + a trend read for the sparkline
and the "since last week" delta. Hermetic: a temp DB is monkeypatched in.
"""
from __future__ import annotations

import sqlite3

import pytest

from services.portfolio import health_history as hh


_DDL = (
    "CREATE TABLE portfolio_health_snapshots ("
    " user_id TEXT NOT NULL, day TEXT NOT NULL, score INTEGER NOT NULL,"
    " computed_at TEXT NOT NULL DEFAULT (datetime('now')),"
    " PRIMARY KEY (user_id, day))"
)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    conn = sqlite3.connect(path)
    conn.execute(_DDL)
    conn.commit()
    conn.close()
    monkeypatch.setattr(hh, "_DB_PATH", path)
    return path


def test_record_and_trend(db):
    for day, score in [("2026-07-01", 30), ("2026-07-03", 34), ("2026-07-08", 40), ("2026-07-10", 42)]:
        hh.record_health_snapshot("u", score, day=day)
    tr = hh.get_health_trend("u", days=30)
    assert tr is not None
    assert tr["spark"] == [30, 34, 40, 42]          # oldest → newest
    # latest day 2026-07-10; ~7d earlier = 2026-07-03 (score 34) → delta = 42 - 34 = 8
    assert tr["delta_7d"] == 8
    assert tr["as_of"] == "2026-07-10"


def test_same_day_is_idempotent(db):
    hh.record_health_snapshot("u", 30, day="2026-07-10")
    hh.record_health_snapshot("u", 35, day="2026-07-10")  # overwrites the same day
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT day, score FROM portfolio_health_snapshots WHERE user_id='u'").fetchall()
    conn.close()
    assert rows == [("2026-07-10", 35)]


def test_single_snapshot_has_no_trend(db):
    hh.record_health_snapshot("u", 42, day="2026-07-10")
    assert hh.get_health_trend("u") is None  # need ≥2 days to show a trend


def test_no_snapshots_returns_none(db):
    assert hh.get_health_trend("u") is None


def test_record_failure_is_swallowed(monkeypatch, tmp_path):
    # Point at a path whose table doesn't exist → record must not raise (never break overview).
    monkeypatch.setattr(hh, "_DB_PATH", tmp_path / "missing.db")
    hh.record_health_snapshot("u", 42)  # should not raise
