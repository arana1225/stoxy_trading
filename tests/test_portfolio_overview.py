"""Tests for services/portfolio/overview.py — Connected Home fan-collect."""
from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from services.portfolio import overview as ov

pytestmark = [pytest.mark.integration, pytest.mark.money]


def _holdings():
    return (
        [{"symbol": "RELIANCE", "exchange": "NSE", "isin": "x", "qty": 10,
          "avg_price": 2400.0, "ltp": 2500.0, "pnl": 1000.0, "day_change": 0.5}],
        "2026-05-25T06:00:00",
        False,
    )


class TestBuildOverview:
    def test_happy_path_composes_all_blocks(self):
        with patch("services.portfolio.sync.get_holdings_for_user", return_value=_holdings()), \
             patch("services.risk.portfolio_decomposer.decompose_from_holdings",
                   return_value={"total_notional_inr": 25000.0, "concentration_warnings": [],
                                 "sector_exposure": {}, "portfolio_metrics": {}}), \
             patch("services.events.builder.get_portfolio_events", return_value={"events": []}), \
             patch("services.brief.builder.get_daily_brief", return_value={"teaser": "hi"}), \
             patch("services.portfolio.overview._guardian_alerts", return_value=[]), \
             patch("services.portfolio.overview._coverage_flags", return_value={"RELIANCE": "READY"}):
            out = ov.build_portfolio_overview("user-1", tier="pro+")
        assert out["as_of"] == "2026-05-25T06:00:00"
        assert out["stale"] is False
        assert out["health"]["total_notional_inr"] == 25000.0
        assert out["holdings_summary"][0]["symbol"] == "RELIANCE"
        assert out["holdings_summary"][0]["ml_coverage"] == "READY"
        assert out["brief_teaser"] == "hi"

    def test_partial_success_when_one_subcall_throws(self):
        with patch("services.portfolio.sync.get_holdings_for_user", return_value=_holdings()), \
             patch("services.risk.portfolio_decomposer.decompose_from_holdings",
                   return_value={"total_notional_inr": 1.0, "concentration_warnings": [],
                                 "portfolio_metrics": {}}), \
             patch("services.events.builder.get_portfolio_events", side_effect=RuntimeError("boom")), \
             patch("services.brief.builder.get_daily_brief", return_value={"teaser": "t"}), \
             patch("services.portfolio.overview._guardian_alerts", return_value=[]), \
             patch("services.portfolio.overview._coverage_flags", return_value={}):
            out = ov.build_portfolio_overview("user-1", tier="pro")
        assert out["events"] == {"events": []}  # failed block degrades to empty, not crash
        assert out["health"]["total_notional_inr"] == 1.0

    def test_no_holdings_returns_status(self):
        with patch("services.portfolio.sync.get_holdings_for_user",
                   return_value=([], "2026-05-25T06:00:00", False)):
            out = ov.build_portfolio_overview("user-1", tier="free")
        assert out["status"] == "no_holdings"

    def test_token_expired_propagates(self):
        with patch("services.portfolio.sync.get_holdings_for_user",
                   side_effect=RuntimeError("access_token invalid")):
            try:
                ov.build_portfolio_overview("user-1", tier="pro")
                assert False, "should raise"
            except ov.TokenExpiredError:
                pass


class TestDegradedHealthContract:
    """A degraded/failed decompose must surface as ``health=None``, never a truthy-but-
    partial dict.

    The frontend gate keys off ``!!overview.health``. ``decompose_from_holdings`` can
    degrade to three *distinct* shapes that are all missing the ``portfolio_metrics``
    contract: ``{}`` (raised / timed out at the 3.5s deadline), ``{"error": ...}``
    (e.g. total_notional<=0), and ``{"status": "no_holdings"}`` (no valid positions).
    An empty dict is falsy but the other two are TRUTHY — so any of them can pass the
    gate and then crash the intelligence panels, which read ``concentration_warnings`` /
    ``portfolio_metrics`` off the (partial) object. Surfacing None makes the gate correct
    for every degraded shape and lets the page render its 'still computing' state."""

    def _run(self, decompose_return):
        with patch("services.portfolio.sync.get_holdings_for_user", return_value=_holdings()), \
             patch("services.risk.portfolio_decomposer.decompose_from_holdings",
                   return_value=decompose_return), \
             patch("services.events.builder.get_portfolio_events", return_value={"events": []}), \
             patch("services.brief.builder.get_daily_brief", return_value={"teaser": "t"}), \
             patch("services.portfolio.overview._guardian_alerts", return_value=[]), \
             patch("services.portfolio.overview._coverage_flags", return_value={}):
            return ov.build_portfolio_overview("user-1", tier="pro")

    def test_empty_health_surfaces_as_null(self):
        # {} = decompose raised or missed the wall-clock deadline (falsy already).
        assert self._run({})["health"] is None

    def test_error_health_surfaces_as_null(self):
        # {"error": ...} is TRUTHY — the naive `health or None` fix would NOT catch it.
        assert self._run({"error": "total_notional_zero_or_negative"})["health"] is None

    def test_no_holdings_decompose_surfaces_as_null(self):
        # {"status": "no_holdings"} is TRUTHY and missing portfolio_metrics too.
        assert self._run({"status": "no_holdings", "reason": "No valid positions found."})["health"] is None

    def test_complete_health_is_preserved(self):
        health = {
            "total_notional_inr": 25000.0,
            "concentration_warnings": [],
            "sector_exposure": [],
            "market_cap_exposure": [],
            "positions_detail": [],
            "portfolio_metrics": {"n_positions": 1},
            "coverage": {},
        }
        assert self._run(health)["health"] == health
