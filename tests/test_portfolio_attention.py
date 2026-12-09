"""
Tests for services.portfolio.attention.build_attention.

Written test-first. All three sources are monkeypatched — no real DB, no network.
"""

from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest


@pytest.fixture
def events_enabled(monkeypatch):
    """Exercise the wired-but-dormant events strand (prod default is off — V8)."""
    monkeypatch.setattr("services.portfolio.attention._EVENTS_ENABLED", True)


# ---------------------------------------------------------------------------
# Helpers to build fake source payloads
# ---------------------------------------------------------------------------

def _make_guardian_rows(n: int = 1) -> list[dict]:
    return [
        {
            "id": f"g{i}",
            "rule_name": f"concentration_alert_{i}",
            "severity": "high",
            "intervention_message": f"Concentration too high in sector {i}",
            "created_at": f"2026-06-28T10:0{i}:00",
        }
        for i in range(n)
    ]


def _make_events_response(n: int = 5) -> dict:
    events = [
        {
            "id": f"e{i}",
            "symbol": f"SYM{i}",
            "event_type": "earnings",
            "event_date": f"2026-07-1{i}",
            "days_away": i + 3,
            "detail": {"historical_stats": {}},
            "push_sent": False,
        }
        for i in range(n)
    ]
    return {"events": events, "event_count": n}


def _make_harvest_response(n_loss: int = 2, n_wait: int = 1) -> dict:
    loss_candidates = [
        {
            "symbol": f"LOSS{i}",
            "lot_open_date": "2026-01-15",
            "days_held": 170 + i,
            "days_to_ltcg": 195 - i,
            "qty_available": 50,
            "unrealised_pnl": round(-(3000.0 + i * 500), 2),
            "type": "stcg_loss",
            "note": f"{195 - i}d to LTCG. Can offset STCG gains now.",
        }
        for i in range(n_loss)
    ]
    wait_candidates = [
        {
            "symbol": f"WAIT{i}",
            "lot_open_date": "2026-03-01",
            "days_held": 120 + i,
            "days_to_ltcg": 245 - i,
            "qty_available": 30,
            "unrealised_pnl": round(2000.0 + i * 300, 2),
            "note": f"{245 - i} days to LTCG eligibility — realising now attracts STCG (20%).",
        }
        for i in range(n_wait)
    ]
    return {
        "user_id": "u1",
        "fy": "2025-26",
        "ltcg_headroom_inr": 125000.0,
        "harvest_candidates": [],
        "wait_candidates": wait_candidates,
        "loss_harvest_candidates": loss_candidates,
        "disclaimer": "Estimates only.",
    }


# ---------------------------------------------------------------------------
# Helpers to patch the three sources
# ---------------------------------------------------------------------------

def _patch_guardian(rows: list[dict]):
    """Patch the SQLite guardian query inside build_attention."""
    import sqlite3

    class _FakeCursor:
        def __init__(self, data):
            self._data = data

        def fetchall(self):
            return [sqlite3.Row.__new__(sqlite3.Row)] * 0 or self._data

    class _FakeConn:
        def __init__(self, data):
            self._data = data
            self.row_factory = None

        def execute(self, *_a, **_kw):
            return _FakeCursor(self._data)

        def close(self):
            pass

    return patch(
        "sqlite3.connect",
        return_value=_FakeConn(rows),
    )


# ---------------------------------------------------------------------------
# Test: ordering + caps
# ---------------------------------------------------------------------------

def test_ordering_and_caps(events_enabled):
    """Guardian (severity=high) item must come first; events capped at 3; total ≤ 10."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=_make_guardian_rows(1),
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value=_make_events_response(5),
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=2, n_wait=1),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    items = result["items"]
    assert "as_of" in result

    # Guardian item must be first (highest severity)
    assert items[0]["type"] == "guardian"

    # Events capped at 3
    event_items = [it for it in items if it["type"] == "event"]
    assert len(event_items) <= 3

    # Total ≤ 10
    assert len(items) <= 10

    # All items have required keys
    required_keys = {"type", "severity", "title", "detail", "href", "as_of"}
    for item in items:
        assert required_keys.issubset(item.keys()), f"Item missing keys: {item}"


# ---------------------------------------------------------------------------
# Test: Axis-B gate (has_trade_history=False → no tax items)
# ---------------------------------------------------------------------------

def test_axis_b_gate_no_tax_without_trade_history():
    """No tax items when has_trade_history=False, even if harvest returns candidates."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=[],
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value={"events": []},
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=3, n_wait=2),
        ) as mock_harvest,
    ):
        result = build_attention("u1", has_trade_history=False)

    tax_items = [it for it in result["items"] if it["type"] == "tax"]
    assert len(tax_items) == 0, "No tax items when has_trade_history=False"
    # harvest should not even be called when has_trade_history=False
    mock_harvest.assert_not_called()


# ---------------------------------------------------------------------------
# Test: resilience — events source raises, feed still returns guardian items
# ---------------------------------------------------------------------------

def test_resilience_events_source_raises(events_enabled):
    """If the events source raises, the feed still returns guardian items (no total failure)."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=_make_guardian_rows(2),
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            side_effect=RuntimeError("events service unavailable"),
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=0, n_wait=0),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    assert "items" in result
    guardian_items = [it for it in result["items"] if it["type"] == "guardian"]
    assert len(guardian_items) == 2, "Guardian items should survive events source failure"

    event_items = [it for it in result["items"] if it["type"] == "event"]
    assert len(event_items) == 0, "No event items when source raises"


# ---------------------------------------------------------------------------
# Test: resilience — guardian source raises
# ---------------------------------------------------------------------------

def test_resilience_guardian_source_raises(events_enabled):
    """If the guardian DB query raises, the feed still returns event items."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            side_effect=RuntimeError("db unavailable"),
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value=_make_events_response(2),
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=0, n_wait=0),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    assert "items" in result
    event_items = [it for it in result["items"] if it["type"] == "event"]
    assert len(event_items) == 2


# ---------------------------------------------------------------------------
# Test: empty — all sources empty → {"items": [], "as_of": <iso>}
# ---------------------------------------------------------------------------

def test_empty_all_sources():
    """All sources empty → items is empty list, as_of is an ISO timestamp."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=[],
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value={"events": []},
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=0, n_wait=0),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    assert result["items"] == []
    assert "as_of" in result
    # as_of should be parseable as ISO datetime
    datetime.datetime.fromisoformat(result["as_of"])


# ---------------------------------------------------------------------------
# Test: tax items are present when has_trade_history=True and candidates exist
# ---------------------------------------------------------------------------

def test_tax_items_present_with_trade_history():
    """Tax items appear when has_trade_history=True and harvest returns candidates."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=[],
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value={"events": []},
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=2, n_wait=1),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    tax_items = [it for it in result["items"] if it["type"] == "tax"]
    assert len(tax_items) > 0, "Expected tax items when has_trade_history=True"
    # Tax items capped at 4
    assert len(tax_items) <= 4


def test_items_link_to_real_routes_not_dead_anchors():
    """Guardian and tax rows must deep-link to real pages, never the dead '#attention'
    self-anchor — clicking that navigates nowhere (there is no #attention element)."""
    from services.portfolio.attention import build_attention

    with (
        patch("services.portfolio.attention._query_guardian_events",
              return_value=_make_guardian_rows(2)),
        patch("services.portfolio.attention.get_portfolio_events",
              return_value={"events": []}),
        patch("services.portfolio.attention.get_harvest_recommendations",
              return_value=_make_harvest_response(n_loss=1, n_wait=1)),
    ):
        result = build_attention("u1", has_trade_history=True)

    items = result["items"]
    assert items, "expected guardian + tax items"
    assert all(it["href"] != "#attention" for it in items), "no dead #attention self-anchors"
    for it in items:
        if it["type"] == "guardian":
            assert it["href"] == "/guardian"
        elif it["type"] == "tax":
            assert it["href"] == "/tax"


# ---------------------------------------------------------------------------
# Test: per-type caps (guardian ≤ 5)
# ---------------------------------------------------------------------------

def test_guardian_cap_at_five():
    """Guardian items are capped at 5 even when DB returns more."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=_make_guardian_rows(8),  # 8 rows from DB (query LIMITs at 10 but cap=5)
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value={"events": []},
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=0, n_wait=0),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    guardian_items = [it for it in result["items"] if it["type"] == "guardian"]
    assert len(guardian_items) <= 5


# ---------------------------------------------------------------------------
# Test: severity ordering (high > med > low)
# ---------------------------------------------------------------------------

def test_severity_ordering(events_enabled):
    """Items with higher severity_num appear before lower ones."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=_make_guardian_rows(1),  # severity=high
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value=_make_events_response(2),  # severity=low
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=1, n_wait=0),  # severity=med
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    items = result["items"]
    if len(items) < 2:
        pytest.skip("Not enough items to verify ordering")

    _SEV = {"high": 3, "med": 2, "low": 1}
    sev_nums = [_SEV.get(it["severity"], 0) for it in items]
    assert sev_nums == sorted(sev_nums, reverse=True), (
        f"Items not sorted by severity desc: {sev_nums}"
    )


# ---------------------------------------------------------------------------
# Test: no BUY/SELL/HOLD language in item title/detail
# ---------------------------------------------------------------------------

def test_no_buy_sell_hold_language(events_enabled):
    """No item title or detail string should contain BUY, SELL, or HOLD (case-insensitive)."""
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=_make_guardian_rows(2),
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value=_make_events_response(3),
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=2, n_wait=1),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    forbidden = {"buy", "sell", "hold"}
    for item in result["items"]:
        for field in ("title", "detail"):
            text = str(item.get(field, "")).lower()
            for word in forbidden:
                assert word not in text.split(), (
                    f"Forbidden word '{word}' found in item {field!r}: {text!r}"
                )


# ---------------------------------------------------------------------------
# Helper: fake holdings-scoped news rows (news_items projection)
# ---------------------------------------------------------------------------

def _make_news_rows() -> list[dict]:
    """Rows as returned by _query_holdings_news (recency-desc). `tickers` is a JSON string."""
    return [
        {
            "title": "Reliance Q1 profit rises 12 percent",
            "excerpt": "The company reported higher refining margins.",
            "source_url": "https://www.nseindia.com/rel-q1",
            "published_at": "2026-07-03T09:00:00",
            "tickers": '["RELIANCE"]',
        },
        {
            "title": "TCS bags large multi-year deal",
            "excerpt": "Order book expands.",
            "source_url": "https://www.bseindia.com/tcs-deal",
            "published_at": "2026-07-02T18:30:00",
            "tickers": '["TCS", "INFY"]',
        },
        {
            "title": "Nifty ends flat amid mixed cues",
            "excerpt": "Broad market unchanged.",
            "source_url": "https://example.com/nifty",
            "published_at": "2026-07-02T16:00:00",
            "tickers": '["INFY"]',  # not held → must be excluded
        },
        {
            "title": "HDFC Bank updates deposit rates",
            "excerpt": "Retail deposit changes announced.",
            "source_url": "https://www.nseindia.com/hdfcbank-rates",
            "published_at": "2026-07-01T11:00:00",
            "tickers": '["HDFCBANK"]',
        },
        {
            "title": "Reliance board to meet next week",
            "excerpt": "Second RELIANCE headline — dedup should drop it.",
            "source_url": "https://www.nseindia.com/rel-board",
            "published_at": "2026-06-30T10:00:00",
            "tickers": '["RELIANCE"]',
        },
    ]


# ---------------------------------------------------------------------------
# Test: news is holdings-scoped, capped at 3, severity=low, deep-links to symbol
# ---------------------------------------------------------------------------

def test_news_items_holdings_scoped_capped_and_ranked():
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=_make_guardian_rows(1),  # high
        ),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value={"events": []},
        ),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=1, n_wait=0),  # med
        ),
        patch(
            "services.portfolio.attention._holdings_symbols",
            return_value=["RELIANCE", "TCS", "HDFCBANK"],
        ),
        patch(
            "services.portfolio.attention._query_holdings_news",
            return_value=_make_news_rows(),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    items = result["items"]
    news_items = [it for it in items if it["type"] == "news"]

    # Capped at 3, one per symbol (dedup), all severity=low
    assert 0 < len(news_items) <= 3
    assert all(it["severity"] == "low" for it in news_items)
    linked_symbols = [it["href"].rsplit("/", 1)[-1] for it in news_items]
    assert len(set(linked_symbols)) == len(linked_symbols), "news deduped by symbol"

    # Only held symbols surface — INFY (not held) is excluded
    assert "INFY" not in linked_symbols
    assert set(linked_symbols).issubset({"RELIANCE", "TCS", "HDFCBANK"})

    # Deep links point at the symbol page; the headline is the detail
    for it in news_items:
        assert it["href"].startswith("/portfolio/")
        assert it["detail"]  # non-empty headline

    # Ranking: guardian(high) first; any tax(med) ranks above every news(low)
    assert items[0]["type"] == "guardian"
    first_news_idx = next(i for i, it in enumerate(items) if it["type"] == "news")
    tax_idxs = [i for i, it in enumerate(items) if it["type"] == "tax"]
    assert all(ti < first_news_idx for ti in tax_idxs), "tax must rank above news"


# ---------------------------------------------------------------------------
# Test: no holdings → no news items (even if news exists)
# ---------------------------------------------------------------------------

def test_news_empty_when_no_holdings():
    from services.portfolio.attention import build_attention

    with (
        patch("services.portfolio.attention._query_guardian_events", return_value=[]),
        patch("services.portfolio.attention.get_portfolio_events", return_value={"events": []}),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=0, n_wait=0),
        ),
        patch("services.portfolio.attention._holdings_symbols", return_value=[]),
        patch("services.portfolio.attention._query_holdings_news", return_value=_make_news_rows()),
    ):
        result = build_attention("u1", has_trade_history=True)

    assert [it for it in result["items"] if it["type"] == "news"] == []


# ---------------------------------------------------------------------------
# Test: resilience — news source raises → feed still returns guardian items
# ---------------------------------------------------------------------------

def test_resilience_news_source_raises():
    from services.portfolio.attention import build_attention

    with (
        patch(
            "services.portfolio.attention._query_guardian_events",
            return_value=_make_guardian_rows(2),
        ),
        patch("services.portfolio.attention.get_portfolio_events", return_value={"events": []}),
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=0, n_wait=0),
        ),
        patch(
            "services.portfolio.attention._holdings_symbols",
            return_value=["RELIANCE"],
        ),
        patch(
            "services.portfolio.attention._query_holdings_news",
            side_effect=RuntimeError("news store unavailable"),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    assert [it for it in result["items"] if it["type"] == "news"] == []
    assert len([it for it in result["items"] if it["type"] == "guardian"]) == 2


# ---------------------------------------------------------------------------
# V8 — the events strand is DORMANT by default (no forward-dated calendar source).
# We do not advertise/emit a capability that can't fire — even if the source returns rows.
# ---------------------------------------------------------------------------

def test_events_dormant_by_default():
    from services.portfolio.attention import build_attention

    with (
        patch("services.portfolio.attention._query_guardian_events", return_value=[]),
        patch(
            "services.portfolio.attention.get_portfolio_events",
            return_value=_make_events_response(5),  # source returns events …
        ) as mock_events,
        patch(
            "services.portfolio.attention.get_harvest_recommendations",
            return_value=_make_harvest_response(n_loss=0, n_wait=0),
        ),
    ):
        result = build_attention("u1", has_trade_history=True)

    # … but none surface, and the dormant strand isn't even queried.
    assert [it for it in result["items"] if it["type"] == "event"] == []
    mock_events.assert_not_called()
