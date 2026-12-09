"""Unit tests for services/risk/portfolio_decomposer.py — P0 bugs B3/B4.

B3 — most positions show "—" for beta/vol because _load_returns only read the
     ~55-symbol features/ dir. Held small-caps have ohlcv_raw/ (488 symbols) but
     no feature parquet, so they got no returns → blank risk.
B4 — portfolio-level beta/vol/VaR were computed off the one covered name, making a
     high-vol small-cap portfolio read as near-zero risk. The fix adds a
     risk_coverage block so partial coverage is surfaced honestly.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd
import pytest

from services.risk import portfolio_decomposer as decomposer


def _write_ohlcv_raw(dirpath: str, symbol: str, n: int = 30, date_col: str = "Date") -> None:
    """Mirror the real ohlcv_raw schema (capital 'Date', lowercase 'close')."""
    dates = pd.bdate_range("2026-01-01", periods=n)
    rng = np.random.default_rng(42)
    closes = 100 + np.cumsum(rng.normal(0, 1.5, n))
    df = pd.DataFrame({
        date_col: dates, "open": closes, "high": closes, "low": closes,
        "close": closes, "volume": 1000, "Ticker": symbol,
    })
    df.to_parquet(os.path.join(dirpath, f"{symbol}_ohlcv.parquet"))


def _write_features(dirpath: str, symbol: str, n: int = 80) -> None:
    dates = pd.bdate_range("2025-09-01", periods=n)
    rng = np.random.default_rng(7)
    closes = 200 + np.cumsum(rng.normal(0, 2.0, n))
    df = pd.DataFrame({"date": dates, "close": closes})
    df.to_parquet(os.path.join(dirpath, f"{symbol}_features.parquet"))


@pytest.fixture
def tmp_output(tmp_path, monkeypatch):
    out = tmp_path / "outputs"
    (out / "features").mkdir(parents=True)
    (out / "ohlcv_raw").mkdir(parents=True)
    # Never hit the network for the NIFTY index during tests.
    monkeypatch.setattr(decomposer, "_fetch_nifty_returns", lambda *a, **k: None)
    return out


def test_load_returns_falls_back_to_ohlcv_raw(tmp_output):
    """B3: a held small-cap with only ohlcv_raw (capital 'Date') still yields returns."""
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "SMALLCAP", n=30)
    ret = decomposer._load_returns("SMALLCAP", str(tmp_output), "date")
    assert ret is not None
    assert len(ret) >= 20


def test_decompose_computes_vol_for_ohlcv_only_symbol(tmp_output):
    """B3/B4: a position with only ohlcv_raw history gets daily_vol_pct (not None)."""
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "SMALLCAP", n=25)
    cfg = {"output_dir": str(tmp_output), "date_column": "date"}
    result = decomposer.decompose_portfolio({"SMALLCAP": 50000}, cfg=cfg)
    detail = result["positions_detail"][0]
    assert detail["daily_vol_pct"] is not None
    # 25 days < 30 → beta stays None honestly (no market data here either)
    assert detail["beta"] is None


def _write_fundamentals(dirpath: str, symbol: str, shares: float) -> None:
    """Minimal fundamentals parquet carrying shares outstanding."""
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-03-31"]),
        "Ordinary Shares Number": [shares],
    })
    df.to_parquet(os.path.join(dirpath, f"{symbol}_fundamentals.parquet"))


def test_derive_mktcap_tier_from_data(tmp_output):
    """PR-1: tier = latest close × shares outstanding, INR thresholds."""
    (tmp_output / "fundamentals").mkdir(exist_ok=True)
    # close ~ 250 (from _write_ohlcv_raw seed) × 2e9 shares ≈ ₹5,000 Cr region → 'mid' or 'large'
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "NEWNAME", n=25)
    _write_fundamentals(str(tmp_output / "fundamentals"), "NEWNAME", shares=3_000_000_000)
    tier = decomposer._derive_mktcap_tier("NEWNAME", str(tmp_output))
    assert tier in ("large", "mid", "small")
    # missing data → None
    assert decomposer._derive_mktcap_tier("NODATA", str(tmp_output)) is None


def test_market_cap_tier_uses_data_fallback(tmp_output, monkeypatch):
    """PR-1: a symbol not in frozensets/taxonomy resolves via the data fallback,
    not 'unknown' — while frozenset names are untouched."""
    (tmp_output / "fundamentals").mkdir(exist_ok=True)
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "OFFUNIV", n=25)
    _write_fundamentals(str(tmp_output / "fundamentals"), "OFFUNIV", shares=50_000_000_000)  # huge → large
    # not in frozensets/taxonomy
    monkeypatch.setattr(decomposer, "_MKTCAP_FROM_TAXONOMY", {})
    assert decomposer._market_cap_tier("OFFUNIV", str(tmp_output)) == "large"
    # a frozenset name still resolves the same regardless of output_dir
    assert decomposer._market_cap_tier("RELIANCE", str(tmp_output)) == "large"
    # no data + not mapped → unknown (honest)
    assert decomposer._market_cap_tier("GHOSTXYZ", str(tmp_output)) == "unknown"


def test_diversification_effective_n(tmp_output):
    """Layer 1: effective N = 1/Σwᵢ²; concentrated books score below the name count."""
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "A", n=25)
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "B", n=25)
    cfg = {"output_dir": str(tmp_output), "date_column": "date"}
    res = decomposer.decompose_portfolio({"A": 90000, "B": 10000}, cfg=cfg)  # 90/10
    d = res["portfolio_metrics"]["diversification"]
    assert d["n_positions"] == 2
    assert 1.1 <= d["effective_n"] <= 1.3      # not 2
    assert d["top5_weight_pct"] == 100.0
    assert isinstance(d["read"], str) and d["read"]


def test_risk_contribution_sums_to_100_over_covered(tmp_output):
    """Layer 1: risk_contribution_pct = wᵢ·σᵢ / Σ(wⱼ·σⱼ); sums to ~100 over vol-covered."""
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "A", n=25)
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "B", n=25)
    cfg = {"output_dir": str(tmp_output), "date_column": "date"}
    res = decomposer.decompose_portfolio({"A": 50000, "B": 50000}, cfg=cfg)
    rc = [p["risk_contribution_pct"] for p in res["positions_detail"]
          if p["risk_contribution_pct"] is not None]
    assert len(rc) == 2
    assert abs(sum(rc) - 100.0) < 0.5


def _write_fundamentals_rv(dirpath: str, symbol: str, roe: float, pe: float) -> None:
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-03-31"]),
        "scrn_roe": [roe],
        "scrn_pe": [pe],
    })
    df.to_parquet(os.path.join(dirpath, f"{symbol}_fundamentals.parquet"))


def test_composition_mix_quality_valuation_coverage(tmp_output, monkeypatch):
    """Layer 1: quality/valuation mix notional-weighted over covered names; a name with
    no fundamentals lowers coverage and is excluded from the buckets."""
    (tmp_output / "fundamentals").mkdir(exist_ok=True)
    for s in ("HI", "LO", "NOF"):
        _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), s, n=25)
    _write_fundamentals_rv(str(tmp_output / "fundamentals"), "HI", roe=22.0, pe=10.0)   # high ROE, cheap
    _write_fundamentals_rv(str(tmp_output / "fundamentals"), "LO", roe=4.0, pe=40.0)    # low ROE, expensive
    # NOF has no fundamentals parquet
    monkeypatch.setattr(decomposer, "SECTOR_MAP", {"HI": "Financials", "LO": "Financials", "NOF": "Financials"})
    cfg = {"output_dir": str(tmp_output), "date_column": "date"}
    res = decomposer.decompose_portfolio({"HI": 40000, "LO": 40000, "NOF": 20000}, cfg=cfg)
    qm = res["portfolio_metrics"]["quality_mix"]
    vm = res["portfolio_metrics"]["valuation_mix"]
    # 2 of 3 names (80% of notional) have fundamentals
    assert qm["coverage_pct"] == 80.0
    assert vm["coverage_pct"] == 80.0
    q = {b["label"]: b["weight_pct"] for b in qm["buckets"]}
    v = {b["label"]: b["weight_pct"] for b in vm["buckets"]}
    # over the covered set (HI+LO, equal notional): 50% high / 50% low ROE; 50% cheap / 50% expensive
    assert q.get("high", 0) == 50.0 and q.get("low", 0) == 50.0
    assert v.get("cheap", 0) == 50.0 and v.get("expensive", 0) == 50.0
    ft = res["portfolio_metrics"]["factor_tilt"]
    assert -1.0 <= ft["quality"] <= 1.0 and -1.0 <= ft["value"] <= 1.0


@pytest.mark.requires_generated_data
def test_all_nse500_symbols_resolve_cap_tier():
    """PR-1: every in-universe (NSE-500) symbol resolves to a non-'unknown' cap tier via
    _market_cap_tier() with the market-cap data fallback (guards against sector/cap drift)."""
    import json
    from core.config import load_stocks_config
    universe = json.load(open("config/nse500_symbols.json"))
    output_dir = load_stocks_config()["output_dir"]
    unknown = [s for s in universe if decomposer._market_cap_tier(s, output_dir) == "unknown"]
    assert unknown == [], f"NSE-500 names with unresolved cap tier: {unknown}"


def test_coverage_block_universe(tmp_output, monkeypatch):
    """PR-2: out-of-universe holdings are listed and excluded from covered weight."""
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "INUNIV", n=25)
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "OUTUNIV", n=25)
    # control universe membership deterministically
    monkeypatch.setattr(decomposer, "SECTOR_MAP", {"INUNIV": "Financials"})
    cfg = {"output_dir": str(tmp_output), "date_column": "date"}
    res = decomposer.decompose_portfolio({"INUNIV": 60000, "OUTUNIV": 40000}, cfg=cfg)
    cov = res["coverage"]
    assert cov["in_universe_n"] == 1
    assert cov["in_universe_symbols"] == ["INUNIV"]
    assert cov["out_of_universe_symbols"] == ["OUTUNIV"]
    assert cov["covered_weight_pct"] == 60.0


def test_risk_coverage_block_reports_partial_beta(tmp_output, monkeypatch):
    """B4: portfolio_metrics must expose a risk_coverage block so partial-coverage
    risk numbers aren't mistaken for whole-portfolio risk."""
    _write_features(str(tmp_output / "features"), "BIGCAP", n=80)
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "SMALLCAP", n=25)
    mkt = pd.Series(
        np.random.default_rng(1).normal(0, 0.01, 200),
        index=pd.bdate_range("2025-08-01", periods=200), name="NIFTY50",
    )
    monkeypatch.setattr(decomposer, "_fetch_nifty_returns", lambda *a, **k: mkt)
    cfg = {"output_dir": str(tmp_output), "date_column": "date"}
    result = decomposer.decompose_portfolio({"BIGCAP": 50000, "SMALLCAP": 50000}, cfg=cfg)

    rc = result["portfolio_metrics"]["risk_coverage"]
    assert rc["n_with_vol"] == 2          # both have vol (features + ohlcv_raw fallback)
    assert rc["n_with_beta"] == 1         # only BIGCAP has enough history + market
    assert rc["beta_coverage_pct"] == 50.0
    assert rc["note"]                     # human-readable partial-coverage note present


# ---------------------------------------------------------------------------
# tz-normalization: ohlcv_raw parquets carry tz-aware (IST +05:30) indices while
# feature parquets and the NIFTY50 series are tz-naive. Beta concatenates a held
# symbol's returns with NIFTY50; a tz mismatch raised
# "Cannot join tz-naive with tz-aware DatetimeIndex", killing the whole
# /portfolio/overview decompose sub-call.
# ---------------------------------------------------------------------------

def test_returns_from_parquet_normalizes_tz_aware(tmp_path):
    """A tz-aware ohlcv parquet must yield a tz-naive returns index (canonical form)."""
    idx = pd.date_range("2026-01-01", periods=12, freq="B", tz="Asia/Kolkata")
    df = pd.DataFrame({"Date": idx, "close": np.linspace(100, 111, 12)})
    p = tmp_path / "TZAWARE_ohlcv.parquet"
    df.to_parquet(p)

    ret = decomposer._returns_from_parquet(str(p), "TZAWARE", "date")

    assert ret is not None and not ret.empty
    assert isinstance(ret.index, pd.DatetimeIndex)
    assert ret.index.tz is None, "returns index must be tz-naive after load"


def test_estimate_beta_handles_mixed_tz():
    """_estimate_beta must align a tz-aware stock series with a tz-naive market
    series (same calendar days) instead of raising a tz-join TypeError."""
    days = pd.date_range("2026-01-01", periods=80, freq="B")
    stock = pd.Series(
        np.random.default_rng(0).normal(0, 0.01, 80),
        index=days.tz_localize("Asia/Kolkata"),  # tz-aware (ohlcv_raw shape)
        name="TZAWARE",
    )
    market = pd.Series(
        np.random.default_rng(1).normal(0, 0.01, 80),
        index=days,  # tz-naive (NIFTY50 shape)
        name="NIFTY50",
    )

    beta = decomposer._estimate_beta(stock, market)  # must not raise

    assert np.isfinite(beta), "overlapping days should produce a finite beta"


# ---------------------------------------------------------------------------
# BUG 1 — "Unknown" sector is a COVERAGE state (out-of-NSE-500), never a
# concentration RISK. It must not fire a SECTOR_CONCENTRATION warning even at
# >30%, while a genuinely-classified sector still warns.
# ---------------------------------------------------------------------------

def test_no_sector_concentration_warning_for_unknown(tmp_output, monkeypatch):
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "COV", n=25)
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "OUT1", n=25)
    _write_ohlcv_raw(str(tmp_output / "ohlcv_raw"), "OUT2", n=25)
    # COV classified as Financials; OUT1/OUT2 fall through to "Unknown"
    monkeypatch.setattr(decomposer, "SECTOR_MAP", {"COV": "Financials"})
    cfg = {"output_dir": str(tmp_output), "date_column": "date"}
    # Financials 40% (covered) ; Unknown 60% (out-of-universe)
    res = decomposer.decompose_portfolio({"COV": 40000, "OUT1": 35000, "OUT2": 25000}, cfg=cfg)
    warns = res["concentration_warnings"]
    # A real classified sector over 30% still warns …
    assert any("SECTOR_CONCENTRATION" in w and "Financials" in w for w in warns), warns
    # … but the out-of-universe "Unknown" bucket never does.
    assert not any("Unknown" in w for w in warns), warns
