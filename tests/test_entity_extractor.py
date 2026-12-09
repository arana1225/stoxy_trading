"""Part 1 Fix 1 — entity extractor must tag tickers deterministically.

Before: extract_entities was LLM-primary; with the LLM unavailable it fell back to
a 50-symbol exact-ticker regex that could not see "Infosys"/"Tata Consultancy".
After: the deterministic NSE alias tagger is the primary ticker source, so tagging
works with NO LLM. The LLM only enriches sectors/event_type and may *add* tickers.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_tags_tickers_with_llm_unavailable(monkeypatch):
    import services.llm.claude_provider as cp
    monkeypatch.setattr(cp, "complete", lambda *a, **k: None)  # LLM down

    from services.news_pipeline.entity_extractor import extract_entities
    out = extract_entities([{"title": "Infosys posts Q1 beat", "excerpt": ""}])
    assert "INFY" in out[0]["tickers"]
    # degrades cleanly on the enrichment fields
    assert out[0]["event_type"] == "general"
    assert out[0]["sectors"] == []


def test_llm_enrichment_merges_with_deterministic_tickers(monkeypatch):
    import json as _json
    import services.llm.claude_provider as cp
    # LLM returns a sector + event_type and an extra ticker the matcher missed.
    monkeypatch.setattr(
        cp, "complete",
        lambda *a, **k: _json.dumps([{"tickers": ["SBIN"], "sectors": ["IT"], "event_type": "earnings"}]),
    )
    from services.news_pipeline.entity_extractor import extract_entities
    out = extract_entities([{"title": "Infosys Q1 results", "excerpt": ""}])
    tickers = set(out[0]["tickers"])
    assert "INFY" in tickers          # deterministic
    assert "SBIN" in tickers          # llm-added, unioned
    assert out[0]["sectors"] == ["IT"]
    assert out[0]["event_type"] == "earnings"


def test_no_duplicate_when_llm_and_matcher_agree(monkeypatch):
    import json as _json
    import services.llm.claude_provider as cp
    monkeypatch.setattr(
        cp, "complete",
        lambda *a, **k: _json.dumps([{"tickers": ["INFY"], "sectors": [], "event_type": "general"}]),
    )
    from services.news_pipeline.entity_extractor import extract_entities
    out = extract_entities([{"title": "Infosys update", "excerpt": ""}])
    assert out[0]["tickers"].count("INFY") == 1
