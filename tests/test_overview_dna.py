"""Phase 2.3 — the `dna` block assembled by the portfolio overview.

Assembles Layer-0 hero data (health score + one-line DNA + "3 things") from the
decompose result + holdings, with the one-liner injectable (day-cached in overview).
"""
from __future__ import annotations

from services.portfolio import overview as ov


def _health():
    return {
        "portfolio_metrics": {
            "diversification": {"effective_n": 3.1, "n_positions": 5, "top5_weight_pct": 80.0, "read": "x"},
            "quality_mix": {"buckets": [{"label": "high", "weight_pct": 100.0}], "coverage_pct": 100.0},
            "risk_coverage": {"vol_coverage_pct": 100.0},
            "portfolio_daily_vol_pct": 1.5,
        },
        "sector_exposure": [
            {"sector": "Financials", "weight_pct": 42.0},
            {"sector": "Unknown", "weight_pct": 10.0},
        ],
        "market_cap_exposure": [
            {"tier": "small", "weight_pct": 60.0},
            {"tier": "large", "weight_pct": 40.0},
        ],
        "positions_detail": [
            {"symbol": "MPL", "weight_pct": 55.0, "risk_contribution_pct": 55.0},
            {"symbol": "X", "weight_pct": 10.0, "risk_contribution_pct": 10.0},
        ],
    }


def test_build_dna_block_assembles():
    holdings = [{"symbol": "MPL", "pnl_pct": -30.0}, {"symbol": "X", "pnl_pct": 5.0}]
    dna = ov.build_dna_block(
        _health(), holdings, guardian_alerts=[], events={"events": []},
        one_line_fn=lambda facts: f"ONE:{facts['top_sector']}:{facts['cap_tilt']}:{facts['top_risk_contributor']}",
    )
    assert 0 <= dna["health"]["score"] <= 100
    # facts extraction: top sector (Unknown excluded), small-cap tilt, top risk contributor
    assert dna["one_line"] == "ONE:Financials:small-cap-heavy:MPL"
    assert isinstance(dna["three_things"], list) and len(dna["three_things"]) <= 3
    types = [t["type"] for t in dna["three_things"]]
    assert "concentration" in types  # MPL 55% single position
    assert "loser" in types          # MPL -30%


def test_build_dna_block_empty_safe():
    dna = ov.build_dna_block({}, [], guardian_alerts=[], events={"events": []},
                             one_line_fn=lambda facts: "OK")
    assert 0 <= dna["health"]["score"] <= 100
    assert dna["one_line"] == "OK"
    assert dna["three_things"] == []


def test_build_dna_block_passes_tax_action():
    """GAP 6: a nearest tax action passed into build_dna_block reaches three_things,
    so the hero can fill a 3rd slot when guardian/event are empty."""
    holdings = [{"symbol": "MPL", "pnl_pct": -30.0}]
    dna = ov.build_dna_block(
        _health(), holdings, guardian_alerts=[], events={"events": []},
        one_line_fn=lambda facts: "x",
        tax_action={"text": "TATASTEEL: 10d to LTCG eligibility",
                    "href": "#attention", "days_to_ltcg": 10},
    )
    types = [t["type"] for t in dna["three_things"]]
    assert "tax" in types, types


def test_nearest_tax_action_reads_open_lots(tmp_path, monkeypatch):
    """GAP 6: the nearest LTCG crossover is read cheaply from persisted user_tax_lots
    (no ledger rebuild / holdings fetch on the perf-critical overview path)."""
    import sqlite3
    from datetime import date, timedelta
    from services.tax.lot_ledger import _current_fy

    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE user_tax_lots (user_id TEXT, symbol TEXT, lot_open_ts TEXT, "
        "lot_close_ts TEXT, ltcg_eligible INT, fy TEXT)"
    )
    fy = _current_fy()
    today = date.today()
    # NEAR crosses LTCG in 20 days; FAR in 100. Nearest must win.
    conn.execute("INSERT INTO user_tax_lots VALUES (?,?,?,?,?,?)",
                 ("u", "NEAR", (today - timedelta(days=345)).isoformat(), None, 0, fy))
    conn.execute("INSERT INTO user_tax_lots VALUES (?,?,?,?,?,?)",
                 ("u", "FAR", (today - timedelta(days=265)).isoformat(), None, 0, fy))
    # A closed lot and an already-LTCG lot must be ignored.
    conn.execute("INSERT INTO user_tax_lots VALUES (?,?,?,?,?,?)",
                 ("u", "CLOSED", (today - timedelta(days=350)).isoformat(), "2026-01-01", 0, fy))
    conn.execute("INSERT INTO user_tax_lots VALUES (?,?,?,?,?,?)",
                 ("u", "OLD", (today - timedelta(days=400)).isoformat(), None, 1, fy))
    conn.commit(); conn.close()

    monkeypatch.setattr(ov, "_DB_PATH", db)
    act = ov._nearest_tax_action("u")
    assert act is not None
    assert act["days_to_ltcg"] == 20
    assert "NEAR" in act["text"]
    assert act["href"] == "#attention"


def test_nearest_tax_action_none_when_no_lots(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE user_tax_lots (user_id TEXT, symbol TEXT, lot_open_ts TEXT, "
        "lot_close_ts TEXT, ltcg_eligible INT, fy TEXT)"
    )
    conn.commit(); conn.close()
    monkeypatch.setattr(ov, "_DB_PATH", db)
    assert ov._nearest_tax_action("u") is None
