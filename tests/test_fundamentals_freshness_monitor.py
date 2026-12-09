"""Per-symbol fundamentals freshness monitor (Z02 permanent fix — keystone).

The existing weekly readiness report tracks freshness per DOMAIN (fundamentals as
a whole, by file mtime). It cannot catch a single ticker whose CONTENT silently
goes stale while peers stay current (HDFCBANK stuck at 2025-06-30 while 51/54
symbols reached 2026-03-31). This monitor scans EVERY symbol's content age and
flags the stragglers proactively — so the next silent gap is caught by ops, not
by a user in chat.

Hermetic — temp parquets, pinned clock; no network.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest

from stocks.data_ingestion.fundamentals_freshness_monitor import (
    scan_fundamentals_freshness,
)


_NOW = datetime(2026, 6, 20, tzinfo=timezone.utc)


def _write_fundamentals(dir_, symbol, latest_date):
    d = dir_ / "fundamentals"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({
        "date": [pd.Timestamp("2024-03-31"), pd.Timestamp(latest_date)],
        "period": ["quarterly", "quarterly"],
        "source": ["yfinance", "yfinance"],
    }).to_parquet(d / f"{symbol}_fundamentals.parquet", index=False)


def _write_features(dir_, symbol, age_days):
    d = dir_ / "features"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({
        "date": [pd.Timestamp("2026-06-19"), pd.Timestamp("2026-06-20")],
        "fundamentals_age_days": [age_days, age_days],
    }).to_parquet(d / f"{symbol}_features.parquet", index=False)


# --- 1. Flags a stale symbol, leaves fresh ones alone -------------------------

def test_flags_stale_symbol_from_fundamentals_parquet(tmp_path):
    _write_fundamentals(tmp_path, "ICICIBANK", "2026-03-31")   # ~81d → fresh
    _write_fundamentals(tmp_path, "HDFCBANK", "2025-06-30")    # ~355d → stale

    report = scan_fundamentals_freshness(
        output_dir=str(tmp_path),
        symbols=["ICICIBANK", "HDFCBANK"],
        now=_NOW,
        max_age_days=120,
    )

    stale_syms = {s["symbol"] for s in report["stale"]}
    assert stale_syms == {"HDFCBANK"}
    assert report["fresh_count"] == 1
    hdfc = next(s for s in report["stale"] if s["symbol"] == "HDFCBANK")
    assert hdfc["age_days"] >= 300
    assert hdfc["latest_date"] == "2025-06-30"


# --- 2. Prefers the features parquet age (what the chat actually shows) --------

def test_prefers_features_fundamentals_age_days(tmp_path):
    # fundamentals parquet looks fresh, but the FEATURES age (what the digest
    # surfaces) is stale → the monitor must trust the user-facing signal.
    _write_fundamentals(tmp_path, "HDFCBANK", "2026-03-31")
    _write_features(tmp_path, "HDFCBANK", age_days=350)

    report = scan_fundamentals_freshness(
        output_dir=str(tmp_path), symbols=["HDFCBANK"], now=_NOW, max_age_days=120,
    )
    assert {s["symbol"] for s in report["stale"]} == {"HDFCBANK"}
    assert report["stale"][0]["source"] == "features"


# --- 3. Missing data is reported distinctly (not silently 'fresh') ------------

def test_missing_symbol_reported(tmp_path):
    _write_fundamentals(tmp_path, "ICICIBANK", "2026-03-31")

    report = scan_fundamentals_freshness(
        output_dir=str(tmp_path), symbols=["ICICIBANK", "WIPRO"], now=_NOW,
    )
    assert "WIPRO" in report["missing"]
    assert report["fresh_count"] == 1


# --- 4. Threshold is honoured -------------------------------------------------

def test_threshold_controls_flagging(tmp_path):
    _write_fundamentals(tmp_path, "SBIN", "2026-01-31")  # ~140d

    lenient = scan_fundamentals_freshness(
        output_dir=str(tmp_path), symbols=["SBIN"], now=_NOW, max_age_days=200,
    )
    strict = scan_fundamentals_freshness(
        output_dir=str(tmp_path), symbols=["SBIN"], now=_NOW, max_age_days=90,
    )
    assert lenient["stale"] == []
    assert {s["symbol"] for s in strict["stale"]} == {"SBIN"}


# --- 5. Healthy universe → ok status, no stale ------------------------------

def test_all_fresh_returns_ok_status(tmp_path):
    _write_fundamentals(tmp_path, "TCS", "2026-03-31")
    _write_fundamentals(tmp_path, "INFY", "2026-03-31")

    report = scan_fundamentals_freshness(
        output_dir=str(tmp_path), symbols=["TCS", "INFY"], now=_NOW, max_age_days=120,
    )
    assert report["status"] == "ok"
    assert report["stale"] == [] and report["missing"] == []


# --- 6. Any stale or missing → degraded status (the alert signal) ------------

def test_stale_sets_degraded_status(tmp_path):
    _write_fundamentals(tmp_path, "HDFCBANK", "2025-06-30")
    report = scan_fundamentals_freshness(
        output_dir=str(tmp_path), symbols=["HDFCBANK"], now=_NOW, max_age_days=120,
    )
    assert report["status"] == "degraded"
