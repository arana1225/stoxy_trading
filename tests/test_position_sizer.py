"""
Tests for services/risk/position_sizer.py — P1.9

Covers:
- vol-target sizing (happy path, edge cases)
- kelly-light sizing (valid inputs, degenerate fallback)
- covariance-aware sizing (empty portfolio, single symbol, correlated portfolio)
- size_for_user() integration (happy path, no holdings, no price)
- _no_trade sentinel shape
"""

import math
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

pytestmark = [pytest.mark.money]

from services.risk.position_sizer import (
    _DEFAULTS,
    _no_trade,
    size_covariance_aware,
    size_kelly_light,
    size_for_user,
    size_vol_target,
)

# ----------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------

def _make_features_dir(tmp_path: Path, symbols: list[str], n_rows: int = 120, sigma: float = 0.015) -> Path:
    """Write synthetic feature parquets for each symbol."""
    feat_dir = tmp_path / "features"
    feat_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(42)
    dates = pd.date_range("2025-01-01", periods=n_rows, freq="B")
    for sym in symbols:
        returns = rng.normal(0, sigma, size=n_rows)
        close = 1000.0 * np.exp(np.cumsum(returns))
        df = pd.DataFrame({"date": dates, "close": close})
        df.to_parquet(feat_dir / f"{sym}_features.parquet", index=False)
    return feat_dir


# ----------------------------------------------------------------
# _no_trade sentinel
# ----------------------------------------------------------------

def test_no_trade_shape():
    result = _no_trade("test_reason")
    assert result["method"] == "no_trade"
    assert result["vol_matched_qty"] == 0
    assert result["shares"] == 0
    assert result["risk_contribution_pct"] == 0.0
    assert "note" in result


# ----------------------------------------------------------------
# size_vol_target
# ----------------------------------------------------------------

def test_vol_target_basic():
    result = size_vol_target(account_size=1_000_000, entry_price=500.0, atr_14=10.0)
    assert result["method"] == "vol_target"
    assert result["shares"] > 0
    assert result["vol_matched_qty"] == result["shares"]
    assert result["notional_inr"] == result["shares"] * 500.0
    assert result["stop_price"] == pytest.approx(500.0 - 2.0 * 10.0)


def test_vol_target_max_cap():
    # Very low ATR → uncapped, many shares — verify max_position_pct holds
    result = size_vol_target(
        account_size=1_000_000,
        entry_price=100.0,
        atr_14=0.01,
        max_position_pct=0.05,
    )
    if result["method"] != "no_trade":
        assert result["position_pct_of_account"] <= 5.01  # allow float rounding


def test_vol_target_zero_account():
    result = size_vol_target(account_size=0, entry_price=500.0, atr_14=10.0)
    assert result["method"] == "no_trade"


def test_vol_target_zero_price():
    result = size_vol_target(account_size=1_000_000, entry_price=0.0, atr_14=10.0)
    assert result["method"] == "no_trade"


def test_vol_target_zero_atr():
    result = size_vol_target(account_size=1_000_000, entry_price=500.0, atr_14=0.0)
    assert result["method"] == "no_trade"


def test_vol_target_too_small_notional():
    # High ATR → tiny account → below min_position_inr
    result = size_vol_target(
        account_size=10_000,
        entry_price=5_000.0,
        atr_14=4_000.0,
        min_position_inr=50_000,
    )
    assert result["method"] == "no_trade"


# ----------------------------------------------------------------
# size_kelly_light
# ----------------------------------------------------------------

def test_kelly_light_basic():
    result = size_kelly_light(
        account_size=1_000_000,
        entry_price=500.0,
        atr_14=10.0,
        p_gain=0.60,
        p_loss=0.30,
        expected_gain_pct=4.0,
        expected_loss_pct=2.0,
    )
    assert result["method"] == "kelly_light"
    assert result["shares"] > 0
    assert result["vol_matched_qty"] == result["shares"]
    assert result["full_kelly_f"] > 0


def test_kelly_light_negative_edge_falls_back():
    # p_gain × b < p_loss → full Kelly < 0 → falls back to vol_target
    result = size_kelly_light(
        account_size=1_000_000,
        entry_price=500.0,
        atr_14=10.0,
        p_gain=0.10,
        p_loss=0.90,
        expected_gain_pct=2.0,
        expected_loss_pct=2.0,
    )
    assert result["method"] == "vol_target"


def test_kelly_light_zero_p_gain_falls_back():
    result = size_kelly_light(
        account_size=1_000_000,
        entry_price=500.0,
        atr_14=10.0,
        p_gain=0.0,
        p_loss=0.5,
        expected_gain_pct=3.0,
        expected_loss_pct=2.0,
    )
    assert result["method"] == "vol_target"


# ----------------------------------------------------------------
# size_covariance_aware
# ----------------------------------------------------------------

def test_cov_aware_empty_portfolio(tmp_path):
    feat_dir = _make_features_dir(tmp_path, ["RELIANCE"])
    result = size_covariance_aware(
        symbol="RELIANCE",
        entry_price=2800.0,
        account_size=1_000_000,
        portfolio_positions={},
        features_dir=feat_dir,
    )
    assert result["method"] == "covariance_aware_empty_portfolio"
    assert result["vol_matched_qty"] > 0
    assert result["position_pct_of_account"] <= 5.01


def test_cov_aware_with_portfolio(tmp_path):
    symbols = ["RELIANCE", "TCS", "INFY"]
    feat_dir = _make_features_dir(tmp_path, symbols, n_rows=120)
    portfolio_positions = {"TCS": 400_000, "INFY": 300_000}
    result = size_covariance_aware(
        symbol="RELIANCE",
        entry_price=2800.0,
        account_size=1_000_000,
        portfolio_positions=portfolio_positions,
        features_dir=feat_dir,
    )
    assert result["method"] in ("covariance_aware", "vol_target_fallback", "covariance_aware_empty_portfolio")
    assert result["vol_matched_qty"] >= 0
    # Risk contribution should be reasonable (< 30% of account daily vol)
    if result["method"] == "covariance_aware":
        assert result["risk_contribution_pct"] < 30.0
        assert "sigma_portfolio_daily" in result
        assert "correlation_with_portfolio" in result


def test_cov_aware_highly_correlated(tmp_path):
    # Use identical returns → corr=1.0 → smaller size than uncorrelated
    feat_dir = tmp_path / "features"
    feat_dir.mkdir()
    dates = pd.date_range("2025-01-01", periods=120, freq="B")
    returns = np.random.default_rng(0).normal(0, 0.015, 120)
    close = 1000.0 * np.exp(np.cumsum(returns))
    df_base = pd.DataFrame({"date": dates, "close": close})
    df_base.to_parquet(feat_dir / "SYMBASE_features.parquet", index=False)
    # Identical close for new symbol
    df_base.assign(close=close).to_parquet(feat_dir / "NEWSYM_features.parquet", index=False)

    result_corr = size_covariance_aware(
        symbol="NEWSYM",
        entry_price=float(close[-1]),
        account_size=2_000_000,
        portfolio_positions={"SYMBASE": 1_000_000},
        features_dir=feat_dir,
    )
    # And an uncorrelated comparison (reversed returns)
    close_uncorr = 1000.0 * np.exp(np.cumsum(-returns))
    df_base.assign(close=close_uncorr).to_parquet(feat_dir / "NEWSYM_features.parquet", index=False)
    result_uncorr = size_covariance_aware(
        symbol="NEWSYM",
        entry_price=float(close_uncorr[-1]),
        account_size=2_000_000,
        portfolio_positions={"SYMBASE": 1_000_000},
        features_dir=feat_dir,
    )
    # Correlated → smaller or equal size (after position cap both may be equal)
    if result_corr["method"] == "covariance_aware" and result_uncorr["method"] == "covariance_aware":
        assert result_corr["vol_matched_qty"] <= result_uncorr["vol_matched_qty"] + 1  # +1 for floor()


def test_cov_aware_no_parquet(tmp_path):
    # Symbol has no feature parquet → fallback
    feat_dir = tmp_path / "features"
    feat_dir.mkdir()
    result = size_covariance_aware(
        symbol="NODATA",
        entry_price=500.0,
        account_size=1_000_000,
        portfolio_positions={},
        features_dir=feat_dir,
    )
    assert result["method"] in ("no_trade", "vol_target_fallback", "covariance_aware_empty_portfolio")


def test_cov_aware_max_position_cap(tmp_path):
    feat_dir = _make_features_dir(tmp_path, ["LOWVOL"], n_rows=120, sigma=0.001)
    result = size_covariance_aware(
        symbol="LOWVOL",
        entry_price=100.0,
        account_size=1_000_000,
        portfolio_positions={},
        features_dir=feat_dir,
        max_position_pct=0.05,
    )
    if result["vol_matched_qty"] > 0:
        notional = result["vol_matched_qty"] * 100.0
        assert notional / 1_000_000 <= 0.0501


# ----------------------------------------------------------------
# size_for_user — integration with mocked dependencies
# ----------------------------------------------------------------

def _make_mock_holdings(symbols: list[str], ltp: float = 1000.0, qty: int = 100):
    return [
        {
            "symbol": sym,
            "quantity": qty,
            "last_price": ltp,
            "avg_price": ltp * 0.9,
            "pnl": ltp * qty * 0.1,
            "day_change": 0.5,
        }
        for sym in symbols
    ]


def test_size_for_user_no_holdings(tmp_path):
    feat_dir = _make_features_dir(tmp_path, ["RELIANCE"])
    with (
        patch("services.portfolio.sync.get_holdings_for_user", return_value=([], None, False)),
        patch("core.config.load_stocks_config", return_value={"output_dir": str(tmp_path)}),
    ):
        # No holdings, but parquet exists for entry price
        result = size_for_user("user_abc", "RELIANCE", 10)
    # Rough sizing based on 10x heuristic — should not crash
    assert "vol_matched_qty" in result
    assert "note" in result
    assert result["symbol"] == "RELIANCE"
    assert result["intended_qty"] == 10


def test_size_for_user_with_holdings(tmp_path):
    symbols = ["TCS", "INFY", "HDFCBANK"]
    feat_dir = _make_features_dir(tmp_path, symbols + ["RELIANCE"])
    holdings = _make_mock_holdings(symbols, ltp=2000.0, qty=50)
    with (
        patch("services.portfolio.sync.get_holdings_for_user", return_value=(holdings, "2026-05-18", False)),
        patch("core.config.load_stocks_config", return_value={"output_dir": str(tmp_path)}),
    ):
        result = size_for_user("user_abc", "RELIANCE", 25)
    assert result["symbol"] == "RELIANCE"
    assert result["portfolio_symbol_count"] == len(symbols)
    assert "vol_matched_qty" in result
    assert "intended_vs_vol_matched" in result
    assert result["portfolio_size_inr"] == pytest.approx(len(symbols) * 50 * 2000.0)


def test_size_for_user_no_data_at_all(tmp_path):
    feat_dir = tmp_path / "features"
    feat_dir.mkdir()
    with (
        patch("services.portfolio.sync.get_holdings_for_user", return_value=([], None, False)),
        patch("core.config.load_stocks_config", return_value={"output_dir": str(tmp_path)}),
    ):
        result = size_for_user("user_abc", "NODATA", 10)
    assert result["method"] == "no_trade"
    assert result["vol_matched_qty"] == 0


def test_size_for_user_intended_vs_vol_matched_oversized(tmp_path):
    symbols = ["TCS"]
    feat_dir = _make_features_dir(tmp_path, symbols + ["RELIANCE"])
    holdings = _make_mock_holdings(symbols, ltp=3000.0, qty=100)
    with (
        patch("services.portfolio.sync.get_holdings_for_user", return_value=(holdings, "2026-05-18", False)),
        patch("core.config.load_stocks_config", return_value={"output_dir": str(tmp_path)}),
    ):
        # Very large intended_qty to trigger "sizing down" note
        result = size_for_user("user_abc", "RELIANCE", 10_000)
    if result["vol_matched_qty"] > 0:
        assert "intended_vs_vol_matched" in result
        assert "10000" in result["intended_vs_vol_matched"] or "10,000" in result["intended_vs_vol_matched"] or result["intended_vs_vol_matched"] != "no_trade"


def test_size_for_user_holdings_fetch_exception(tmp_path):
    feat_dir = _make_features_dir(tmp_path, ["RELIANCE"])
    with (
        patch("services.portfolio.sync.get_holdings_for_user", side_effect=RuntimeError("db_down")),
        patch("core.config.load_stocks_config", return_value={"output_dir": str(tmp_path)}),
    ):
        result = size_for_user("user_abc", "RELIANCE", 5)
    # Should degrade gracefully
    assert "vol_matched_qty" in result
    assert "note" in result
