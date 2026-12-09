"""T1/T2 — current India tax facts seeded into the definitions store.

Round-2 benchmark misses:
  T1 (P11) buyback: Stoxy said "taxed at company level, not shareholders" — that's
     the pre-Oct-2024 regime. Current law: deemed dividend in the SHAREHOLDER's
     hands at slab + 10% TDS (Section 115QA abolished).
  T2 (P10) wash-sale: Stoxy hedged "may be scrutinised as non-bonafide" — India has
     NO wash-sale rule; sell-at-loss-and-rebuy is legitimate. (The 30-day rule is US.)

Root cause: the definitions store lacked these, so the LLM answered from stale,
US-contaminated training memory. These lock the seeded content + that both are
registered as volatile (tax-sensitive, always refreshed/verified).
"""
from __future__ import annotations

import sqlite3

import pytest

pytestmark = [pytest.mark.unit]


def _entry(slug):
    from scripts.seed_definitions import _DEFINITIONS
    return next((d for d in _DEFINITIONS if d["slug"] == slug), None)


def test_buyback_definition_is_current_not_stale():
    e = _entry("buyback-tax")
    assert e is not None, "buyback-tax must be seeded"
    b = e["body"].lower()
    assert "2024" in b and "dividend" in b and "shareholder" in b
    assert "115qa" in b                       # references the abolished company-level section
    assert "abolished" in b                   # old company-level tax is gone
    assert "slab" in b                        # current: dividend at slab in shareholder's hands
    # Any old framing must be explicitly labelled as the superseded pre-Oct-2024 rule.
    assert "pre-oct-2024" in b or "pre-2024" in b


def test_washsale_definition_says_india_has_no_wash_sale():
    e = _entry("tax-loss-harvesting")
    assert e is not None, "tax-loss-harvesting must be seeded"
    b = e["body"].lower()
    assert "no wash-sale" in b or "no wash sale" in b
    assert "united states" in b or "u.s." in b   # names it as a US rule that doesn't apply here


def test_both_are_registered_volatile():
    # Tax facts must be in the volatile registry so they're always re-upserted on
    # seed and checked by refresh_definitions against live sources.
    from scripts.refresh_definitions import _VOLATILE
    slugs = {v["slug"] for v in _VOLATILE}
    assert "buyback-tax" in slugs
    assert "tax-loss-harvesting" in slugs


def test_seed_and_lookup_returns_current_tax_facts(tmp_path):
    """End-to-end: seed into a temp store, then retrieve via the same FTS5 MATCH
    shape Tier-2 uses — buyback and harvesting come back with current framing."""
    from scripts.seed_definitions import seed_definitions

    db = tmp_path / "defs.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        """
        CREATE VIRTUAL TABLE definitions USING fts5(
            id UNINDEXED, slug UNINDEXED, source_id UNINDEXED, source_url UNINDEXED,
            term, body, updated_at UNINDEXED, tokenize='porter unicode61'
        )
        """
    )
    conn.commit()
    conn.close()

    written = seed_definitions(db_path=str(db))
    assert written >= 2

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        bb = conn.execute(
            "SELECT body FROM definitions WHERE definitions MATCH 'buyback'"
        ).fetchall()
        assert bb, "buyback lookup must return a row"
        bb_body = " ".join(r["body"].lower() for r in bb)
        assert "shareholder" in bb_body and "dividend" in bb_body

        ws = conn.execute(
            "SELECT body FROM definitions WHERE definitions MATCH 'harvesting OR wash'"
        ).fetchall()
        assert ws, "harvesting/wash-sale lookup must return a row"
        ws_body = " ".join(r["body"].lower() for r in ws)
        assert "no wash-sale" in ws_body or "no wash sale" in ws_body
    finally:
        conn.close()
