"""Goal-based stock screener — deterministic, read-only.

The screener answers "which named stocks MATCH the criteria I stated?" with
transparent, scored evidence. It is DATA, not advice:

  - NO buy/sell/hold verdict, NO "top pick"/"best", NO price target, NO predicted return.
  - Each candidate carries evidence only: the raw numbers it was judged on and which
    of the caller's criteria it matched.
  - Candidates are ranked by FIT to the requested criteria, never by "best to buy".

It reads the cross-sectional universe snapshot (`_universe_latest`) and applies
percentile thresholds computed FROM that universe, so the bar is relative and
self-calibrating rather than hardcoded. Criteria use AND semantics: a stock
qualifies only if it matches every criterion the caller specified.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from services.coverage.coverage_levels import get_coverage_level
from services.digest.symbol_digest import _dividends, _universe_latest

logger = logging.getLogger("stoxy.screener")

# --- Universe quantile thresholds (tunable) ----------------------------------
# These are the cross-sectional cut points computed from the live universe each
# call. Kept as named constants so the bar is easy to retune without hunting
# through the algorithm.
_VOL_Q = 0.25        # "low risk": volatility at or below the 25th percentile
_ROE_Q = 0.75        # "low risk"/quality: ROE at or above the 75th percentile
_PE_TERCILE = 0.33   # "cheap": positive P/E at or below the 33rd percentile
_MOM_Q = 0.67        # "high risk"/growth: momentum at or above the 67th percentile
_DIV_MIN_PCT = 2.0   # "dividend focus": trailing yield must be >= 2.0%

# Coverage tiers that are too thin to screen on — skipped entirely so we never
# surface a candidate we can't stand behind with evidence.
_EXCLUDED_TIERS = {"out_of_coverage", "tier_3_minimal"}


def _finite_series(u: pd.DataFrame, col: str) -> pd.Series:
    """Numeric, finite-only view of a universe column (empty if column absent)."""
    if col not in u.columns:
        return pd.Series(dtype=float)
    s = pd.to_numeric(u[col], errors="coerce")
    return s[np.isfinite(s)]


def _quantile_or_none(s: pd.Series, q: float) -> Optional[float]:
    """Quantile of a finite series, or None when there's nothing to rank."""
    if s is None or s.empty:
        return None
    val = float(s.quantile(q))
    return val if np.isfinite(val) else None


def _num(row: pd.Series, col: str) -> Optional[float]:
    """Read a single finite float off a row, or None."""
    if col not in row.index:
        return None
    try:
        v = float(row[col])
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def screen_stocks(criteria: dict) -> dict:
    """Return named stock candidates matching `criteria`, with scored evidence.

    Args:
        criteria: all keys optional —
            risk_level: "low" | "medium" | "high" | None
            dividend_focus: bool
            valuation_pref: "cheap" | None
            growth_focus: bool
            max_results: int (default 5)

    Returns:
        {
          "criteria_echo": <the criteria passed in>,
          "universe_size": int,
          "candidates": [
            {
              "symbol": str,
              "fit_reasons": [str, ...],      # human-readable matched criteria
              "evidence": {                   # raw numbers it was judged on
                "volatility": float | None,
                "roe": float | None,
                "pe": float | None,
                "dividend_yield_pct": float | None,
                "momentum": float | None,
                "coverage_tier": str,
              },
            },
            ...
          ],
          "note": str,
        }

    Never raises: on any internal error returns an empty, honest result. The
    output contains NO verdict/signal/recommendation field — candidates are
    ranked by fit to the requested criteria only.
    """
    criteria = criteria or {}
    try:
        return _screen(criteria)
    except Exception as exc:  # noqa: BLE001
        logger.exception("screen_stocks failed: %s", exc)
        return {
            "criteria_echo": criteria,
            "candidates": [],
            "note": "Screener temporarily unavailable.",
            "universe_size": 0,
        }


def _screen(criteria: dict) -> dict:
    risk_level = criteria.get("risk_level")
    dividend_focus = bool(criteria.get("dividend_focus"))
    valuation_pref = criteria.get("valuation_pref")
    growth_focus = bool(criteria.get("growth_focus"))
    max_results = int(criteria.get("max_results", 5) or 5)
    if max_results < 1:
        max_results = 1

    u = _universe_latest()
    if u is None or u.empty:
        return {
            "criteria_echo": criteria,
            "universe_size": 0,
            "candidates": [],
            "note": "No universe data available.",
        }

    universe_size = int(len(u))

    # A criterion only constrains the result if the caller actually asked for it.
    wants_low_risk = risk_level == "low"
    wants_high_risk = risk_level == "high"
    wants_dividend = dividend_focus
    wants_cheap = valuation_pref == "cheap"
    wants_growth = growth_focus

    any_criteria = wants_low_risk or wants_high_risk or wants_dividend or wants_cheap or wants_growth
    if not any_criteria:
        return {
            "criteria_echo": criteria,
            "universe_size": universe_size,
            "candidates": [],
            "note": "Specify at least one criterion (risk, dividend, valuation, growth).",
        }

    # Cross-sectional thresholds from the universe (finite values only).
    vol_q25 = _quantile_or_none(_finite_series(u, "volatility"), _VOL_Q)
    roe_q75 = _quantile_or_none(_finite_series(u, "fund_return_on_equity"), _ROE_Q)
    pe_positive = _finite_series(u, "scrn_pe")
    pe_positive = pe_positive[pe_positive > 0]
    pe_t33 = _quantile_or_none(pe_positive, _PE_TERCILE)
    mom_q67 = _quantile_or_none(_finite_series(u, "momentum"), _MOM_Q)

    candidates: List[Dict[str, Any]] = []

    for _, row in u.iterrows():
        symbol = row.get("__symbol")
        if not symbol:
            continue
        symbol = str(symbol)

        # Coverage gate — skip thin / uncovered names entirely.
        try:
            tier = get_coverage_level(symbol).get("tier", "out_of_coverage")
        except Exception:  # noqa: BLE001
            tier = "out_of_coverage"
        if tier in _EXCLUDED_TIERS:
            continue

        vol = _num(row, "volatility")
        roe = _num(row, "fund_return_on_equity")
        pe = _num(row, "scrn_pe")
        mom = _num(row, "momentum")

        fit_reasons: List[str] = []
        # Per-dimension normalized fit contributions (each in [0, 1]); summed to
        # form fit_strength so ranking reflects how strongly a name clears the
        # requested bars. Direction documented per dimension below.
        fit_terms: List[float] = []
        qualifies = True

        # --- Risk: low (STRICT — low vol AND high quality) -------------------
        if wants_low_risk:
            ok = (
                vol is not None
                and roe is not None
                and vol_q25 is not None
                and roe_q75 is not None
                and vol <= vol_q25
                and roe >= roe_q75
            )
            if ok:
                fit_reasons.append("low realized volatility (bottom quartile)")
                fit_reasons.append("ROE in top quartile")
                # Lower vol = better fit; higher ROE = better fit.
                fit_terms.append(_invert_norm(vol, _finite_series(u, "volatility")))
                fit_terms.append(_norm(roe, _finite_series(u, "fund_return_on_equity")))
            else:
                qualifies = False

        # --- Risk: high (momentum-led) --------------------------------------
        if wants_high_risk:
            ok = mom is not None and mom_q67 is not None and mom >= mom_q67
            if ok:
                fit_reasons.append("12-month momentum top tercile")
                fit_terms.append(_norm(mom, _finite_series(u, "momentum")))
            else:
                qualifies = False

        # --- Valuation: cheap (positive P/E in bottom tercile) ---------------
        if wants_cheap:
            ok = pe is not None and pe_t33 is not None and 0 < pe <= pe_t33
            if ok:
                fit_reasons.append("P/E in cheapest third")
                # Lower P/E = better value fit.
                fit_terms.append(_invert_norm(pe, pe_positive))
            else:
                qualifies = False

        # --- Growth: momentum top tercile -----------------------------------
        if wants_growth:
            ok = mom is not None and mom_q67 is not None and mom >= mom_q67
            if ok:
                fit_reasons.append("12-month momentum top tercile")
                fit_terms.append(_norm(mom, _finite_series(u, "momentum")))
            else:
                qualifies = False

        # --- Dividend (network call — only when requested) -------------------
        dividend_yield: Optional[float] = None
        if wants_dividend:
            div = _dividends(symbol, _num(row, "close")) or {}
            dividend_yield = div.get("yield_pct")
            ok = dividend_yield is not None and dividend_yield >= _DIV_MIN_PCT
            if ok:
                fit_reasons.append(f"dividend yield {dividend_yield:.2f}% ≥ {_DIV_MIN_PCT:g}%")
                # Higher yield over the threshold = stronger fit (scaled gently).
                fit_terms.append(min(1.0, dividend_yield / 10.0))
            else:
                qualifies = False

        if not qualifies:
            continue

        # fit_strength: sum of normalized evidence on the requested dimensions.
        # Higher = clears the requested bars more strongly. Used ONLY to order
        # the matched set; it is not surfaced as a verdict or score.
        fit_strength = float(sum(fit_terms))

        candidates.append({
            "symbol": symbol,
            "_fit_strength": fit_strength,
            "fit_reasons": fit_reasons,
            "evidence": {
                "volatility": vol,
                "roe": roe,
                "pe": pe,
                "dividend_yield_pct": dividend_yield,
                "momentum": mom,
                "coverage_tier": tier,
            },
        })

    # Rank by fit to the criteria (desc); tie-break by symbol for determinism.
    candidates.sort(key=lambda c: (-c["_fit_strength"], c["symbol"]))
    candidates = candidates[:max_results]
    for c in candidates:
        c.pop("_fit_strength", None)

    if candidates:
        note = f"{len(candidates)} name(s) matched all your filters, ranked by fit."
    else:
        note = "No names cleared all your filters."

    return {
        "criteria_echo": criteria,
        "universe_size": universe_size,
        "candidates": candidates,
        "note": note,
    }


def _norm(value: Optional[float], series: pd.Series) -> float:
    """Percentile rank of `value` within `series` in [0, 1] (higher value -> higher).

    Returns 0.5 when ranking is impossible (sparse / no-variance series), so a
    matched dimension still contributes a neutral amount to fit_strength.
    """
    if value is None:
        return 0.0
    s = series.dropna() if series is not None else pd.Series(dtype=float)
    if len(s) < 2 or float(s.std()) < 1e-12:
        return 0.5
    return float((s <= value).mean())


def _invert_norm(value: Optional[float], series: pd.Series) -> float:
    """Like `_norm` but lower raw value -> higher fit (for vol / P/E)."""
    if value is None:
        return 0.0
    s = series.dropna() if series is not None else pd.Series(dtype=float)
    if len(s) < 2 or float(s.std()) < 1e-12:
        return 0.5
    return float((s >= value).mean())
