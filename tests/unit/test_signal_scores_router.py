"""Phase 1 — GET /signals/{symbol} router tests (TDD RED phase).

Tests verify:
  - 200 + correct shape when signal rows exist
  - 404 when no data for symbol
  - Response includes both core and technical keys when present
  - score values are integers in 0–10 range
  - No directional investment advice leaks through (SEBI safety)
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from fastapi import FastAPI
    from api.routers.signal_scores import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=True)


_FAKE_SCORES = {
    "technical": [
        {
            "dimension": "momentum",
            "score": 7,
            "label": "Momentum",
            "description": "1-month return ranks at the 70th percentile",
            "source_feature": "return_21d",
            "computed_method": "percentile_vs_universe",
            "as_of": "2026-06-05",
            "computed_at": "2026-06-06T10:00:00",
        },
        {
            "dimension": "trend",
            "score": 6,
            "label": "Trend",
            "description": "Price above MA",
            "source_feature": "price_vs_ma_10",
            "computed_method": "ratio_normalized",
            "as_of": "2026-06-05",
            "computed_at": "2026-06-06T10:00:00",
        },
    ]
}


class TestGetSignals:
    def test_returns_200_with_data(self, client):
        """GET /signals/RELIANCE returns 200 and scores dict when data exists."""
        with patch("api.routers.signal_scores.get_latest_scores", return_value=_FAKE_SCORES):
            resp = client.get("/signals/RELIANCE")
        assert resp.status_code == 200
        body = resp.json()
        assert "technical" in body
        assert len(body["technical"]) == 2

    def test_returns_404_when_no_data(self, client):
        """GET /signals/UNKNOWNSYM returns 404 when no rows exist."""
        with patch("api.routers.signal_scores.get_latest_scores", return_value={}):
            resp = client.get("/signals/UNKNOWNSYM")
        assert resp.status_code == 404

    def test_symbol_uppercased(self, client):
        """Symbol is normalised to uppercase before lookup."""
        captured = {}

        def fake_get(symbol, **kw):
            captured["symbol"] = symbol
            return _FAKE_SCORES

        with patch("api.routers.signal_scores.get_latest_scores", side_effect=fake_get):
            client.get("/signals/reliance")

        assert captured["symbol"] == "RELIANCE"

    def test_each_entry_has_required_keys(self, client):
        """Each dimension entry in the response has all required fields."""
        with patch("api.routers.signal_scores.get_latest_scores", return_value=_FAKE_SCORES):
            resp = client.get("/signals/RELIANCE")
        body = resp.json()
        for entry in body["technical"]:
            assert "dimension" in entry
            assert "score" in entry
            assert "label" in entry
            assert "description" in entry
            assert "as_of" in entry

    def test_scores_are_integers_in_range(self, client):
        """All score values must be integers in [0, 10]."""
        with patch("api.routers.signal_scores.get_latest_scores", return_value=_FAKE_SCORES):
            resp = client.get("/signals/RELIANCE")
        body = resp.json()
        for cls_entries in body.values():
            if not isinstance(cls_entries, list):
                continue
            for entry in cls_entries:
                assert isinstance(entry["score"], int)
                assert 0 <= entry["score"] <= 10

    def test_response_contains_disclaimer(self, client):
        """Response must include the SEBI disclaimer note."""
        with patch("api.routers.signal_scores.get_latest_scores", return_value=_FAKE_SCORES):
            resp = client.get("/signals/RELIANCE")
        body = resp.json()
        assert "note" in body
        note = body["note"].lower()
        # Must contain a grounding disclaimer — no buy/sell/hold language
        assert "not" in note or "signal" in note or "data" in note

    def test_no_buy_sell_in_descriptions(self, client):
        """Description fields must not contain imperative buy/sell language."""
        with patch("api.routers.signal_scores.get_latest_scores", return_value=_FAKE_SCORES):
            resp = client.get("/signals/RELIANCE")
        body = resp.json()
        for cls_entries in body.values():
            if not isinstance(cls_entries, list):
                continue
            for entry in cls_entries:
                desc = entry.get("description", "").lower()
                for bad in ("buy", "sell", "you should", "recommend"):
                    assert bad not in desc, f"imperative language '{bad}' in description: {desc}"
