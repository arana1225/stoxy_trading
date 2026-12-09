"""Chunk-aware universe for batched ingestion (rate-limit-friendly NSE-500).

The fetch steps hit external APIs (yfinance/Screener/NSE) that rate-limit at 504
symbols. get_universe(chunk="K/M") returns a deterministic contiguous slice so a
cron run processes one batch; staggered cron slots cover the whole universe over
time. STOXY_UNIVERSE_CHUNK lets cron inject the chunk into module main()s (which
call get_universe() with no args) without changing their signatures.

Chunking applies to FETCH only — feature builds run on the full universe (their
cross-sectional ranks/percentiles need every symbol). Hermetic — temp universe.
"""
from __future__ import annotations

import json

import pytest

import core.config as cc


@pytest.fixture
def universe10(tmp_path, monkeypatch):
    f = tmp_path / "nse500_symbols.json"
    f.write_text(json.dumps([f"SYM{i:02d}" for i in range(10)]))
    monkeypatch.setattr(cc, "_NSE500_PATH", str(f))
    monkeypatch.delenv("STOXY_UNIVERSE_CHUNK", raising=False)
    return f


def test_chunk_returns_contiguous_slice(universe10):
    # 10 symbols, 5 chunks → 2 each.
    assert cc.get_universe(chunk="1/5") == ["SYM00", "SYM01"]
    assert cc.get_universe(chunk="3/5") == ["SYM04", "SYM05"]
    assert cc.get_universe(chunk="5/5") == ["SYM08", "SYM09"]


def test_chunks_are_disjoint_and_cover_universe(universe10):
    seen: list[str] = []
    for k in range(1, 6):
        seen.extend(cc.get_universe(chunk=f"{k}/5"))
    assert sorted(seen) == [f"SYM{i:02d}" for i in range(10)]
    assert len(seen) == len(set(seen))  # disjoint


def test_uneven_chunks_cover_all(universe10):
    # 10 symbols, 3 chunks → 4,4,2 (ceil-based), all covered, none dropped.
    seen: list[str] = []
    for k in range(1, 4):
        seen.extend(cc.get_universe(chunk=f"{k}/3"))
    assert sorted(seen) == [f"SYM{i:02d}" for i in range(10)]


def test_chunk_1_of_1_is_full_universe(universe10):
    assert len(cc.get_universe(chunk="1/1")) == 10


def test_env_var_chunk_respected_when_no_arg(universe10, monkeypatch):
    monkeypatch.setenv("STOXY_UNIVERSE_CHUNK", "2/5")
    assert cc.get_universe() == ["SYM02", "SYM03"]


def test_explicit_chunk_overrides_env(universe10, monkeypatch):
    monkeypatch.setenv("STOXY_UNIVERSE_CHUNK", "2/5")
    assert cc.get_universe(chunk="1/5") == ["SYM00", "SYM01"]


def test_no_chunk_returns_full(universe10):
    assert len(cc.get_universe()) == 10


@pytest.mark.parametrize("bad", ["0/5", "6/5", "5/0", "abc", "1/0", "-1/5", "1/-2", "1"])
def test_invalid_chunk_raises(universe10, bad):
    with pytest.raises(ValueError):
        cc.get_universe(chunk=bad)


def test_invalid_env_chunk_raises(universe10, monkeypatch):
    monkeypatch.setenv("STOXY_UNIVERSE_CHUNK", "9/5")
    with pytest.raises(ValueError):
        cc.get_universe()
