"""
Tests for services/portfolio/dna.py

Written FIRST (TDD): all tests expected to FAIL until dna.py is implemented.
"""

from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# compose_one_line tests
# ---------------------------------------------------------------------------

class TestComposeOneLine:
    """Tests for compose_one_line(facts) -> str."""

    def test_llm_unavailable_returns_nonempty_str(self, monkeypatch):
        """When LLM returns None the function falls back to a deterministic template."""
        import services.portfolio.dna as dna
        monkeypatch.setattr(dna, "complete", lambda *a, **kw: None)

        facts = {
            "cap_tilt": "small-cap-heavy",
            "top_sector": "Technology",
            "top_sector_pct": 42.5,
            "n_positions": 12,
            "top_risk_contributor": "INFY",
        }
        result = dna.compose_one_line(facts)

        assert isinstance(result, str)
        assert len(result) > 0

    def test_llm_unavailable_no_advice_words(self, monkeypatch):
        """Template fallback must never contain imperative advice words buy/sell/hold.

        We use word-boundary matching so that legitimate words like 'holdings'
        or 'household' are not false-positives.
        """
        import re
        import services.portfolio.dna as dna
        monkeypatch.setattr(dna, "complete", lambda *a, **kw: None)

        facts = {
            "cap_tilt": "large-cap-heavy",
            "top_sector": "Banking",
            "top_sector_pct": 55.0,
            "n_positions": 8,
        }
        result = dna.compose_one_line(facts)

        for word in ("buy", "sell", "hold"):
            pattern = re.compile(rf"\b{word}\b", re.IGNORECASE)
            assert not pattern.search(result), (
                f"Forbidden word '{word}' (whole word) found in: {result!r}"
            )

    def test_llm_unavailable_mentions_sector_when_present(self, monkeypatch):
        """Template should mention top_sector when it is provided."""
        import services.portfolio.dna as dna
        monkeypatch.setattr(dna, "complete", lambda *a, **kw: None)

        facts = {
            "cap_tilt": "mid-cap-heavy",
            "top_sector": "Pharma",
            "top_sector_pct": 38.0,
            "n_positions": 15,
        }
        result = dna.compose_one_line(facts)

        assert "Pharma" in result, f"Expected 'Pharma' in: {result!r}"

    def test_llm_unavailable_empty_facts(self, monkeypatch):
        """Empty facts dict should not raise; fallback still returns a string."""
        import services.portfolio.dna as dna
        monkeypatch.setattr(dna, "complete", lambda *a, **kw: None)

        result = dna.compose_one_line({})

        assert isinstance(result, str)
        assert len(result) > 0

    def test_llm_result_passes_through_guard(self, monkeypatch):
        """A valid LLM result is routed through guard and returned as a string."""
        import services.portfolio.dna as dna

        llm_text = "A small-cap heavy portfolio concentrated in Technology."
        monkeypatch.setattr(dna, "complete", lambda *a, **kw: llm_text)

        facts = {"n_positions": 5}
        result = dna.compose_one_line(facts)

        assert isinstance(result, str)
        assert len(result) > 0
        # The guard may append the standard disclaimer; the original text should
        # appear somewhere in the result.
        assert "Technology" in result or "portfolio" in result.lower()

    def test_returns_plain_string_not_none(self, monkeypatch):
        """compose_one_line always returns str, never None."""
        import services.portfolio.dna as dna
        monkeypatch.setattr(dna, "complete", lambda *a, **kw: None)

        result = dna.compose_one_line({"n_positions": 3})

        assert result is not None
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# three_things tests
# ---------------------------------------------------------------------------

def _build_rich_overview():
    """
    Overview with: 40% concentration (1 position), -30% loser, 1 guardian alert,
    2 events.  Expected ranking (descending score):
      concentration score = clamp((40-10)/40, 0, 1) = 0.75  → high
      loser         score = clamp(30/50, 0, 1)       = 0.60  → med
      guardian      score = 0.70                              → high
      event         score = 0.40                              → med
    Top-3 by score: concentration (0.75) → guardian (0.70) → loser (0.60).
    """
    return {
        "health": {
            "portfolio_metrics": {
                "diversification": {
                    "top5_weight_pct": 65.0,
                }
            },
            "positions_detail": [
                {"symbol": "BIGTICK", "weight_pct": 40.0},
                {"symbol": "MEDTICK", "weight_pct": 20.0},
                {"symbol": "LOWTICK", "weight_pct": 10.0},
            ],
        },
        "holdings_summary": [
            {"symbol": "BIGTICK", "pnl_pct": 15.0},
            {"symbol": "BADTICK", "pnl_pct": -30.0},
            {"symbol": "OKSTOCK", "pnl_pct": 5.0},
        ],
        "guardian_alerts": [
            {
                "intervention_message": "BIGTICK has breached your 30% drawdown threshold.",
                "symbol": "BIGTICK",
            }
        ],
        "events": {
            "events": [
                {"symbol": "RELIANCE", "event_type": "Earnings", "date": "2026-07-15"},
                {"symbol": "INFY", "event_type": "Board Meeting", "date": "2026-07-20"},
            ]
        },
    }


class TestThreeThings:
    """Tests for three_things(overview) -> list[dict]."""

    def test_returns_exactly_3_items(self):
        """With 4 candidates (concentration, loser, guardian, event) → capped at 3."""
        from services.portfolio.dna import three_things

        result = three_things(_build_rich_overview())

        assert isinstance(result, list)
        assert len(result) == 3

    def test_items_have_required_keys(self):
        """Each item must have type, severity, text, href."""
        from services.portfolio.dna import three_things

        result = three_things(_build_rich_overview())

        for item in result:
            for key in ("type", "severity", "text", "href"):
                assert key in item, f"Missing key '{key}' in {item}"

    def test_ordered_by_descending_score(self):
        """First item should be concentration (score 0.75), third loser (0.60)."""
        from services.portfolio.dna import three_things

        result = three_things(_build_rich_overview())

        # Severity ordering: first must be "high", not "low"
        assert result[0]["severity"] in ("high",), (
            f"Expected first item severity='high', got {result[0]['severity']!r}"
        )
        # The highest-score candidate is concentration
        assert result[0]["type"] == "concentration", (
            f"Expected concentration first, got {result[0]['type']!r}"
        )

    def test_concentration_text_mentions_symbol_and_weight(self):
        """Concentration candidate text should mention the heavy ticker and its weight."""
        from services.portfolio.dna import three_things

        result = three_things(_build_rich_overview())

        concentration_items = [i for i in result if i["type"] == "concentration"]
        assert concentration_items, "No concentration item found"
        text = concentration_items[0]["text"]
        assert "BIGTICK" in text
        assert "40" in text  # the 40% weight

    def test_severity_labels(self):
        """All returned items have valid severity values."""
        from services.portfolio.dna import three_things

        result = three_things(_build_rich_overview())

        for item in result:
            assert item["severity"] in ("high", "med", "low"), (
                f"Invalid severity {item['severity']!r}"
            )

    def test_empty_overview_returns_empty_list(self):
        """three_things({}) must return [] without raising."""
        from services.portfolio.dna import three_things

        result = three_things({})

        assert result == []

    def test_empty_overview_does_not_raise(self):
        """Robustness: partial overview with missing nested keys should not raise."""
        from services.portfolio.dna import three_things

        partial = {
            "health": {},
            "holdings_summary": [],
            "guardian_alerts": [],
        }
        # Should not raise
        result = three_things(partial)
        assert isinstance(result, list)

    def test_href_values_are_strings(self):
        """All href values are non-empty strings."""
        from services.portfolio.dna import three_things

        result = three_things(_build_rich_overview())

        for item in result:
            assert isinstance(item["href"], str)
            assert len(item["href"]) > 0

    def test_loser_text_mentions_symbol_and_pct(self):
        """Loser candidate text should mention BADTICK and 30% loss."""
        from services.portfolio.dna import three_things

        overview = {
            "health": {
                "portfolio_metrics": {"diversification": {}},
                "positions_detail": [],
            },
            "holdings_summary": [
                {"symbol": "BADTICK", "pnl_pct": -30.0},
            ],
            "guardian_alerts": [],
            "events": {},
        }
        result = three_things(overview)

        loser_items = [i for i in result if i["type"] == "loser"]
        assert loser_items, "No loser item found"
        text = loser_items[0]["text"]
        assert "BADTICK" in text
        assert "30" in text

    def test_guardian_text_uses_intervention_message(self):
        """Guardian item text is the intervention_message (truncated to 90 chars)."""
        from services.portfolio.dna import three_things

        msg = "BIGTICK has breached your 30% drawdown threshold."
        overview = {
            "health": {
                "portfolio_metrics": {"diversification": {}},
                "positions_detail": [],
            },
            "holdings_summary": [],
            "guardian_alerts": [{"intervention_message": msg}],
            "events": {},
        }
        result = three_things(overview)

        guardian_items = [i for i in result if i["type"] == "guardian"]
        assert guardian_items, "No guardian item found"
        assert guardian_items[0]["text"] == msg[:90]

    def test_no_tax_candidate(self):
        """three_things must never emit a type='tax' item (out of scope for v1)."""
        from services.portfolio.dna import three_things

        result = three_things(_build_rich_overview())

        types = [i["type"] for i in result]
        assert "tax" not in types, f"Unexpected 'tax' candidate in result: {types}"


# ---------------------------------------------------------------------------
# GAP 6 — a nearest tax action is an eligible "thing to look at" (spec §193/§274).
# When overview carries tax_action, three_things must surface a tax candidate so
# the hero can fill a 3rd slot instead of stopping at 2.
# ---------------------------------------------------------------------------

def test_three_things_surfaces_tax_action():
    from services.portfolio.dna import three_things

    overview = {
        "health": {"positions_detail": [{"symbol": "A", "weight_pct": 12.0}]},
        "holdings_summary": [],
        "guardian_alerts": [],
        "events": {"events": []},
        "tax_action": {
            "text": "TATASTEEL: 10d to LTCG eligibility",
            "href": "#attention",
            "days_to_ltcg": 10,
        },
    }
    result = three_things(overview)
    tax = [i for i in result if i["type"] == "tax"]
    assert len(tax) == 1, f"expected a tax candidate, got {[i['type'] for i in result]}"
    assert "TATASTEEL" in tax[0]["text"]
    assert tax[0]["href"] == "#attention"
    assert tax[0]["severity"] in ("high", "med", "low")


def test_three_things_no_tax_when_absent():
    """No tax_action → no tax candidate (existing behaviour preserved)."""
    from services.portfolio.dna import three_things

    result = three_things(_build_rich_overview())  # fixture has no tax_action
    assert not any(i["type"] == "tax" for i in result)
