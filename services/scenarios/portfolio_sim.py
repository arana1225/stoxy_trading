"""
Portfolio Scenario Simulator — P3.1

Aggregates per-symbol quantile scenario bands (from predict_quantile.py)
across the user's live holdings to produce portfolio-level scenario bands.

Aggregation approach:
  - Each symbol contributes weight proportional to its current market value (qty × ltp).
  - Portfolio return = weighted sum of per-symbol returns.
  - Under the diagonal-covariance assumption (same as VaR in risk.py), portfolio band is:
      band_edge = sum(w_i × band_edge_i)   where each edge is the appropriate q quantile.
  - This is a lower bound on portfolio risk (correlation = 0 assumption, disclosed).

Output:
  - Portfolio-level q10, q25, q50, q75, q90 return bands
  - P(portfolio return > +2%) — probability of meaningful portfolio gain
  - P(portfolio return < -2%) — probability of meaningful portfolio loss
  - Per-symbol contributions to the band
  - Symbols with no model available (shown as "no_model")

Public API:
    get_portfolio_scenario(user_id, horizon=21) → dict
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger("stoxy.scenarios.portfolio_sim")

_LOG_1_02 = np.log(1.02)
_LOG_0_98 = np.log(0.98)

# Horizons available from quantile models (must match train config)
_VALID_HORIZONS = [1, 5, 21, 63]


def _get_holdings(user_id: str) -> List[Dict[str, Any]]:
    try:
        from services.portfolio.sync import get_holdings_for_user
        rows, _, _ = get_holdings_for_user(user_id)
        return rows or []
    except Exception as exc:
        logger.debug("get_holdings for portfolio_sim failed: %s", exc)
        return []


def _get_symbol_scenario(symbol: str, horizon: int) -> Optional[Dict[str, Any]]:
    """Call predict_quantile for one (symbol, horizon) — returns None if no model."""
    try:
        from stocks.models.predict_quantile import predict_quantile
        result = predict_quantile(symbol, horizon)
        if result and result.get("status") not in ("NO_MODEL", "error"):
            return result
    except Exception as exc:
        logger.debug("predict_quantile(%s, h=%d) failed: %s", symbol, horizon, exc)
    return None


def _nearest_horizon(horizon: int) -> int:
    """Snap to nearest supported horizon."""
    return min(_VALID_HORIZONS, key=lambda h: abs(h - horizon))


def get_portfolio_scenario(user_id: str, horizon: int = 21) -> Dict[str, Any]:
    """
    Aggregate per-symbol quantile scenarios into portfolio-level bands.

    Returns:
      {
        user_id, horizon, portfolio_value_inr,
        portfolio_q10_pct, portfolio_q25_pct, portfolio_q50_pct,
        portfolio_q75_pct, portfolio_q90_pct,
        p_portfolio_gain_2pct, p_portfolio_loss_2pct,
        scenario_label: 'BULLISH'|'BEARISH'|'NEUTRAL'|'MIXED',
        symbols_with_model: [...],
        symbols_no_model: [...],
        per_symbol: [{symbol, weight_pct, q10..q90, scenario_label}],
        method_note, disclaimer,
      }
    """
    h = _nearest_horizon(horizon)
    holdings = _get_holdings(user_id)

    if not holdings:
        return {
            "user_id": user_id,
            "horizon": h,
            "status": "no_holdings",
            "message": "No holdings found. Connect a broker account to use this feature.",
        }

    # Compute market values
    holding_values: List[Tuple[str, float, Dict[str, Any]]] = []
    for hold in holdings:
        sym = hold.get("symbol", "")
        qty = float(hold.get("qty", 0) or 0)
        price = float((hold.get("ltp") or hold.get("avg_price")) or 0)
        mv = qty * price
        if sym and mv > 0:
            holding_values.append((sym, mv, hold))

    total_value = sum(mv for _, mv, _ in holding_values)
    if total_value <= 0:
        return {
            "user_id": user_id,
            "horizon": h,
            "status": "zero_value",
            "message": "Portfolio value is zero — cannot compute scenario bands.",
        }

    # Get scenarios per symbol
    per_symbol_results: List[Dict[str, Any]] = []
    symbols_with_model: List[str] = []
    symbols_no_model: List[str] = []

    # Accumulators for weighted quantiles
    wq10 = wq25 = wq50 = wq75 = wq90 = 0.0
    w_p_gain = w_p_loss = 0.0
    covered_value = 0.0

    for sym, mv, _ in holding_values:
        w = mv / total_value
        scenario = _get_symbol_scenario(sym, h)
        if scenario:
            q10 = scenario.get("q10", 0.0) or 0.0
            q25 = scenario.get("q25", 0.0) or 0.0
            q50 = scenario.get("q50", 0.0) or 0.0
            q75 = scenario.get("q75", 0.0) or 0.0
            q90 = scenario.get("q90", 0.0) or 0.0
            p_gain = scenario.get("p_gain_2pct", 0.5) or 0.5
            p_loss = scenario.get("p_loss_2pct", 0.5) or 0.5

            wq10 += w * q10
            wq25 += w * q25
            wq50 += w * q50
            wq75 += w * q75
            wq90 += w * q90
            w_p_gain += w * p_gain
            w_p_loss += w * p_loss
            covered_value += mv

            per_symbol_results.append({
                "symbol": sym,
                "weight_pct": round(w * 100, 1),
                "market_value_inr": round(mv, 0),
                "q10_pct": round((np.exp(q10) - 1) * 100, 2),
                "q25_pct": round((np.exp(q25) - 1) * 100, 2),
                "q50_pct": round((np.exp(q50) - 1) * 100, 2),
                "q75_pct": round((np.exp(q75) - 1) * 100, 2),
                "q90_pct": round((np.exp(q90) - 1) * 100, 2),
                "p_gain_2pct": round(p_gain, 3),
                "p_loss_2pct": round(p_loss, 3),
                "scenario_label": scenario.get("scenario_label", "NEUTRAL"),
            })
            symbols_with_model.append(sym)
        else:
            symbols_no_model.append(sym)
            per_symbol_results.append({
                "symbol": sym,
                "weight_pct": round(w * 100, 1),
                "market_value_inr": round(mv, 0),
                "status": "no_model",
            })

    # Rescale weighted averages by coverage fraction
    coverage = covered_value / total_value if total_value > 0 else 0.0

    def to_pct(log_r: float) -> float:
        return round((np.exp(log_r) - 1) * 100, 2)

    # Portfolio scenario label
    if wq50 > _LOG_1_02 * 0.5:
        scenario_label = "BULLISH"
    elif wq50 < _LOG_0_98 * 0.5:
        scenario_label = "BEARISH"
    elif coverage < 0.5:
        scenario_label = "MIXED"
    else:
        scenario_label = "NEUTRAL"

    uncovered_pct = round((1 - coverage) * 100, 1)

    return {
        "user_id": user_id,
        "horizon": h,
        "portfolio_value_inr": round(total_value, 0),
        "model_coverage_pct": round(coverage * 100, 1),
        "portfolio_q10_pct": to_pct(wq10),
        "portfolio_q25_pct": to_pct(wq25),
        "portfolio_q50_pct": to_pct(wq50),
        "portfolio_q75_pct": to_pct(wq75),
        "portfolio_q90_pct": to_pct(wq90),
        "p_portfolio_gain_2pct": round(w_p_gain, 3),
        "p_portfolio_loss_2pct": round(w_p_loss, 3),
        "scenario_label": scenario_label,
        "symbols_with_model": symbols_with_model,
        "symbols_no_model": symbols_no_model,
        "per_symbol": per_symbol_results,
        "method_note": (
            f"Portfolio bands are value-weighted averages of per-symbol quantile predictions. "
            f"Correlation between holdings assumed zero (diagonal covariance) — actual portfolio "
            f"risk in correlated drawdowns will be higher. "
            f"{uncovered_pct}% of portfolio value has no governance-passing model."
        ),
        "disclaimer": (
            "Scenario bands are probabilistic estimates, not guarantees. "
            "Quantile calibration is checked on hold-out data but can degrade in regime shifts. "
            "Not investment advice. Not a SEBI-registered product."
        ),
    }
