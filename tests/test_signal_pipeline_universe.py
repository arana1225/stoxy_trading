"""signal_ingestion_pipeline uses the canonical NSE-500 universe (scale-up).

signal_scores (Chat-v2 retrieval) is derived from feature parquets by core_writer.
The pipeline must drive off the same config-driven NSE-500 universe as the rest of
the app (core.config.get_universe), so the signal layer covers the whole universe
and reports its own coverage gaps — not an empty `symbols` config key.
"""
from __future__ import annotations

import pytest

import pipelines.signal_ingestion_pipeline as sip
import core.config as cc


def test_load_universe_uses_get_universe(monkeypatch):
    monkeypatch.setattr(cc, "get_universe", lambda cfg=None: ["AAA", "BBB", "CCC"])
    universe = sip._load_universe()
    assert universe == ["AAA", "BBB", "CCC"]


def test_load_universe_is_nse500_scale():
    # Against real config: NSE-500 scale, not the 50-symbol training list.
    universe = sip._load_universe()
    assert len(universe) >= 400, f"signal pipeline universe should be NSE-500 scale, got {len(universe)}"
