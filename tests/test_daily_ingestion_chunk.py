"""daily_ingestion_pipeline fundamentals step is chunk-aware (NSE-500 batching).

step_fundamentals iterates the whole universe and hits yfinance per symbol, so it
must honour the chunk selector (via get_universe) like the eod fetch phase. The
news poller already self-batches by day-of-year rotation, so it's left as-is.
"""
from __future__ import annotations

import pytest

import pipelines.daily_ingestion_pipeline as dip


def test_step_fundamentals_uses_get_universe(monkeypatch):
    monkeypatch.setattr(dip, "get_universe", lambda: ["AAA", "BBB", "CCC"])

    import scripts.ingest_fundamentals as ing
    seen = []
    monkeypatch.setattr(ing, "ingest_symbol_fundamentals", lambda sym: seen.append(sym) or 1)

    result = dip.step_fundamentals()

    assert seen == ["AAA", "BBB", "CCC"], "must process exactly the get_universe() list"
    assert result["status"] == "ok"
    assert result["total"] == 3


def test_step_fundamentals_respects_chunk(monkeypatch):
    # get_universe honours the chunk arg; step_fundamentals must pass through whatever
    # the (chunk-aware) get_universe returns — here a 1-symbol slice.
    monkeypatch.setattr(dip, "get_universe", lambda: ["ONLYONE"])
    import scripts.ingest_fundamentals as ing
    seen = []
    monkeypatch.setattr(ing, "ingest_symbol_fundamentals", lambda sym: seen.append(sym) or 1)

    dip.step_fundamentals()
    assert seen == ["ONLYONE"]
