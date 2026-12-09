"""Freshness-aware fallback in fundamentals ingestion (Z02 root cause).

yfinance intermittently serves TRUNCATED-but-non-empty quarterly data for a
specific ticker (observed: HDFCBANK.NS ends 2025-06-30 while peers reach
2026-03-31). The old fallback only fired when the primary returned EMPTY, so a
stale-but-non-empty primary was accepted silently and the alternate source was
never consulted.

These tests pin the fixed contract:
  * a stale (older than the staleness threshold) but non-empty primary triggers
    the fallback;
  * the fresher of the two frames is returned;
  * a FRESH primary short-circuits — the fallback is never called;
  * if the fallback is unavailable or not fresher, the primary is kept (never
    discard usable data, never crash).

Hermetic — fetchers are monkeypatched; no network.
"""
from __future__ import annotations

import pandas as pd
import pytest

import stocks.data_ingestion.fetch_fundamentals as ff


def _frame(latest_period: str) -> pd.DataFrame:
    """Minimal fundamentals frame with one quarterly row at `latest_period`."""
    return pd.DataFrame(
        {
            "date": [pd.Timestamp(latest_period)],
            "period": ["quarterly"],
            "Net Interest Income": [100.0],
        }
    )


_TODAY = pd.Timestamp("2026-06-20")
_STALE = "2025-06-30"   # ~12 months behind → stale
_FRESH = "2026-03-31"   # last completed FY quarter → fresh


def test_stale_primary_triggers_fallback(monkeypatch):
    calls = {"yf": 0, "fh": 0}

    def fake_yf(ticker, start, end):
        calls["yf"] += 1
        return _frame(_STALE)

    def fake_fh(ticker, start, end):
        calls["fh"] += 1
        return _frame(_FRESH)

    monkeypatch.setattr(ff, "_fetch_yfinance_fundamentals", fake_yf)
    monkeypatch.setattr(ff, "_fetch_finnhub_financials_reported", fake_fh)

    out = ff.fetch_fundamentals_quarterly("HDFCBANK", None, _TODAY, today=_TODAY)

    assert calls["yf"] == 1
    assert calls["fh"] == 1, "stale non-empty primary must consult the fallback"
    assert pd.to_datetime(out["date"]).max() == pd.Timestamp(_FRESH)


def test_fresh_primary_short_circuits(monkeypatch):
    calls = {"fh": 0}

    monkeypatch.setattr(ff, "_fetch_yfinance_fundamentals",
                        lambda t, s, e: _frame(_FRESH))

    def fake_fh(ticker, start, end):
        calls["fh"] += 1
        return _frame(_FRESH)

    monkeypatch.setattr(ff, "_fetch_finnhub_financials_reported", fake_fh)

    out = ff.fetch_fundamentals_quarterly("ICICIBANK", None, _TODAY, today=_TODAY)

    assert calls["fh"] == 0, "a fresh primary must NOT call the fallback"
    assert pd.to_datetime(out["date"]).max() == pd.Timestamp(_FRESH)


def test_fallback_not_fresher_keeps_primary(monkeypatch):
    # Fallback returns data, but it is no fresher than the (stale) primary.
    monkeypatch.setattr(ff, "_fetch_yfinance_fundamentals",
                        lambda t, s, e: _frame(_STALE))
    monkeypatch.setattr(ff, "_fetch_finnhub_financials_reported",
                        lambda t, s, e: _frame("2025-03-31"))  # older than primary

    out = ff.fetch_fundamentals_quarterly("X", None, _TODAY, today=_TODAY)

    # Keep the better (newer) of the two — the primary's 2025-06-30.
    assert pd.to_datetime(out["date"]).max() == pd.Timestamp(_STALE)


def test_fallback_empty_keeps_stale_primary(monkeypatch):
    # If the fallback yields nothing, we must still return the stale primary
    # rather than None — stale data still feeds the honest freshness label.
    monkeypatch.setattr(ff, "_fetch_yfinance_fundamentals",
                        lambda t, s, e: _frame(_STALE))
    monkeypatch.setattr(ff, "_fetch_finnhub_financials_reported",
                        lambda t, s, e: None)

    out = ff.fetch_fundamentals_quarterly("X", None, _TODAY, today=_TODAY)

    assert out is not None and not out.empty
    assert pd.to_datetime(out["date"]).max() == pd.Timestamp(_STALE)


def test_both_empty_returns_none(monkeypatch):
    monkeypatch.setattr(ff, "_fetch_yfinance_fundamentals", lambda t, s, e: None)
    monkeypatch.setattr(ff, "_fetch_finnhub_financials_reported", lambda t, s, e: None)

    out = ff.fetch_fundamentals_quarterly("X", None, _TODAY, today=_TODAY)
    assert out is None
