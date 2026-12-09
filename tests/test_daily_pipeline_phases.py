"""daily_eod_pipeline phase/chunk batching (rate-limit-friendly NSE-500).

The fetch phase is chunkable (STOXY_UNIVERSE_CHUNK injected for staggered cron
runs); the build phase always runs the full universe (cross-sectional features).
These tests pin the contract without running any real module (run_module mocked).
"""
from __future__ import annotations

import os

import pytest

import pipelines.daily_eod_pipeline as dep


def _record_run_module(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(dep, "run_module", lambda name, critical=True: calls.append(name))
    return calls


@pytest.fixture(autouse=True)
def _clean_chunk_env(monkeypatch):
    monkeypatch.delenv("STOXY_UNIVERSE_CHUNK", raising=False)


# --- phase dispatch + chunk env lifecycle -------------------------------------

def test_fetch_phase_sets_chunk_env_and_skips_build(monkeypatch):
    seen = {}
    monkeypatch.setattr(dep, "_run_fetch_phase",
                        lambda cfg: seen.update(chunk_during_fetch=os.getenv("STOXY_UNIVERSE_CHUNK")))
    build_called = {"v": False}
    monkeypatch.setattr(dep, "_run_build_phase", lambda cfg: build_called.update(v=True))

    dep.main(["--phase", "fetch", "--chunk", "2/5"])

    assert seen["chunk_during_fetch"] == "2/5", "fetch phase must see the chunk env"
    assert build_called["v"] is False, "fetch phase must not run the build"
    assert os.getenv("STOXY_UNIVERSE_CHUNK") is None, "chunk env must be cleared after the run"


def test_build_phase_runs_full_universe_no_chunk(monkeypatch):
    monkeypatch.setenv("STOXY_UNIVERSE_CHUNK", "9/9")  # stale leftover
    seen = {}
    monkeypatch.setattr(dep, "_run_build_phase",
                        lambda cfg: seen.update(chunk_during_build=os.getenv("STOXY_UNIVERSE_CHUNK")))
    fetch_called = {"v": False}
    monkeypatch.setattr(dep, "_run_fetch_phase", lambda cfg: fetch_called.update(v=True))

    dep.main(["--phase", "build"])

    assert seen["chunk_during_build"] is None, "build phase must run the FULL universe (no chunk)"
    assert fetch_called["v"] is False


def test_bad_chunk_spec_fails_loud(monkeypatch):
    monkeypatch.setattr(dep, "_run_fetch_phase", lambda cfg: None)
    monkeypatch.setattr(dep, "_run_build_phase", lambda cfg: None)
    with pytest.raises(ValueError):
        dep.main(["--phase", "fetch", "--chunk", "9/5"])


# --- phase membership: fetch = external pulls, build = local builds + predict --

def test_fetch_phase_runs_only_fetch_modules(monkeypatch):
    calls = _record_run_module(monkeypatch)
    # Stub the readiness preamble + cadence gate (imported inside the phase fn).
    import stocks.data_ingestion.source_readiness as sr
    import stocks.data_ingestion.refresh_policy as rp
    monkeypatch.setattr(sr, "ensure_source_readiness", lambda cfg, logger_override=None: {"sample_tickers": []})
    monkeypatch.setattr(rp, "build_weekly_readiness_report", lambda cfg: {"domains": {}})
    monkeypatch.setattr(rp, "should_refresh_domain",
                        lambda cfg, d: (True, "test", type("S", (), {"file_count": 0, "latest_age_days": 0.0})()))

    dep._run_fetch_phase({})

    assert any("fetch_stocks_ohlcv_daily" in c for c in calls)
    assert any("fetch_fundamentals" in c for c in calls)
    assert not any("build_" in c for c in calls), "fetch phase must not build features"
    assert not any("daily_predict" in c for c in calls)


def test_build_phase_runs_builds_and_predict_not_fetch(monkeypatch):
    calls = _record_run_module(monkeypatch)
    # Stub the in-process freshness monitor so the build phase is hermetic.
    import stocks.data_ingestion.fundamentals_freshness_monitor as fm
    monkeypatch.setattr(fm, "scan_fundamentals_freshness", lambda cfg=None: {
        "total": 0, "fresh_count": 0, "stale": [], "missing": [], "max_age_days": 120, "status": "ok"})
    monkeypatch.setattr(fm, "log_freshness_report", lambda rep, logger_override=None: None)

    dep._run_build_phase({})

    assert any("build_stock_features" in c for c in calls)
    assert any("build_sector_features" in c for c in calls)
    assert any("daily_predict" in c for c in calls)
    assert not any("fetch_" in c for c in calls), "build phase must not fetch"
