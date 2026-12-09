"""HIGH #2 — /strategies must not recompute the full-universe parquet scan on every
call. Strategy signals derive from EOD feature parquets that refresh once daily, so
results are cached per (strategy, symbols, trading-day). This is what stops the
endpoint from hanging/blocking under repeated load (benchmark 2026-06-25).

Cache must return independent copies so a consumer mutating its result can't poison
the next caller.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_strategy_signals_cached_within_day(monkeypatch):
    import services.strategies.runner as runner
    runner._cached_strategy_signals.cache_clear()

    calls = {"n": 0}

    def fake_compute(strategy_name, symbols=None, **kw):
        calls["n"] += 1
        return {"strategy": strategy_name, "signals": [{"symbol": "X"}], "symbol_count": 1}

    monkeypatch.setattr(runner, "_compute_strategy_signals", fake_compute)
    monkeypatch.setattr(runner, "_today_key", lambda: "2026-06-26")

    r1 = runner.get_strategy_signals("nifty_momentum", symbols=["TCS"])
    r2 = runner.get_strategy_signals("nifty_momentum", symbols=["TCS"])
    assert calls["n"] == 1          # second call served from cache
    assert r1 == r2

    # returned objects are independent copies — mutating one must not affect the cache
    r1["signals"].append({"symbol": "Y"})
    r3 = runner.get_strategy_signals("nifty_momentum", symbols=["TCS"])
    assert len(r3["signals"]) == 1


def test_strategy_signals_recomputes_next_day(monkeypatch):
    import services.strategies.runner as runner
    runner._cached_strategy_signals.cache_clear()

    calls = {"n": 0}
    monkeypatch.setattr(
        runner, "_compute_strategy_signals",
        lambda s, symbols=None, **k: (calls.__setitem__("n", calls["n"] + 1) or {"strategy": s}),
    )
    day = {"d": "2026-06-26"}
    monkeypatch.setattr(runner, "_today_key", lambda: day["d"])

    runner.get_strategy_signals("nifty_momentum", symbols=["TCS"])
    day["d"] = "2026-06-27"
    runner.get_strategy_signals("nifty_momentum", symbols=["TCS"])
    assert calls["n"] == 2          # new day busts cache


def test_strategy_signals_kwargs_bypass_cache(monkeypatch):
    import services.strategies.runner as runner
    runner._cached_strategy_signals.cache_clear()

    calls = {"n": 0}
    monkeypatch.setattr(
        runner, "_compute_strategy_signals",
        lambda s, symbols=None, **k: (calls.__setitem__("n", calls["n"] + 1) or {"strategy": s}),
    )
    monkeypatch.setattr(runner, "_today_key", lambda: "2026-06-26")

    # Non-default kwargs change the result → must never be served from the day cache.
    runner.get_strategy_signals("nifty_momentum", symbols=["TCS"], threshold=0.5)
    runner.get_strategy_signals("nifty_momentum", symbols=["TCS"], threshold=0.5)
    assert calls["n"] == 2
