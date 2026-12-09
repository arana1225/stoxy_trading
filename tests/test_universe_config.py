"""Config-driven universe with a training carve-out (NSE-500 scale-up).

The whole app scales to NSE 500 EXCEPT model training:
  * get_universe()        -> canonical NSE-500 (config/nse500_symbols.json),
                             used by every pre-training step (data fetch, feature
                             build, coverage, chat, freshness monitor).
  * get_training_symbols()-> focused TRAINING subset (explicit `training_symbols`
                             in config, else the historical `underlyings`).

Config-driven: updating nse500_symbols.json scales the whole app; training stays
pinned to its own list. Hermetic — temp universe file, no network.
"""
from __future__ import annotations

import json

import pytest

import core.config as cc


@pytest.fixture
def universe_file(tmp_path, monkeypatch):
    f = tmp_path / "nse500_symbols.json"
    f.write_text(json.dumps([f"SYM{i:03d}" for i in range(504)]))
    monkeypatch.setattr(cc, "_NSE500_PATH", str(f))
    return f


def test_get_universe_reads_nse500_file(universe_file):
    u = cc.get_universe({"underlyings": ["RELIANCE"]})
    assert len(u) == 504
    assert "SYM000" in u and "SYM503" in u


def test_get_universe_falls_back_to_underlyings_when_file_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(cc, "_NSE500_PATH", str(tmp_path / "missing.json"))
    u = cc.get_universe({"underlyings": ["RELIANCE", "tcs"]})
    assert u == ["RELIANCE", "TCS"]   # normalised upper, no universe file


def test_get_universe_empty_file_falls_back(tmp_path, monkeypatch):
    f = tmp_path / "nse500_symbols.json"
    f.write_text("[]")
    monkeypatch.setattr(cc, "_NSE500_PATH", str(f))
    assert cc.get_universe({"underlyings": ["RELIANCE"]}) == ["RELIANCE"]


def test_get_training_symbols_prefers_explicit_key():
    ts = cc.get_training_symbols({"training_symbols": ["TCS", "INFY"], "underlyings": ["A", "B", "C"]})
    assert ts == ["TCS", "INFY"]


def test_get_training_symbols_falls_back_to_underlyings():
    ts = cc.get_training_symbols({"underlyings": ["RELIANCE", "TCS"]})
    assert ts == ["RELIANCE", "TCS"]


def test_training_is_decoupled_from_universe(universe_file):
    """The whole point: universe = 504, training stays its focused list."""
    cfg = {"underlyings": ["RELIANCE", "TCS", "INFY"]}  # historical focused list
    assert len(cc.get_universe(cfg)) == 504           # app scales
    assert cc.get_training_symbols(cfg) == ["RELIANCE", "TCS", "INFY"]  # training does not
