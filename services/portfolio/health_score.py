"""
Transparent 0-100 portfolio health score — pure function, no I/O.

The score is the coverage-scaled average of four components (each max=25).
Components whose coverage falls below _COVERAGE_FLOOR are excluded from
the aggregate (score=None) rather than silently inflating/deflating the total.
The aggregate is then rescaled over the scored components so that missing
data never caps an otherwise excellent portfolio.

Tunable constants (all documented below):
    _COVERAGE_FLOOR : minimum coverage_pct (0-100) before a coverage-dependent
                      component is included in the aggregate.
    _DIV_FULL_N     : effective-N at which diversification scores full marks.
    _CONC_LOW       : top-5 weight below which concentration is perfect (0 penalty).
    _CONC_HIGH      : top-5 weight at/above which concentration scores 0.
    _VOL_CALM       : daily portfolio vol (%) below which risk_posture is perfect.
    _VOL_HOT        : daily portfolio vol (%) at/above which risk_posture scores 0.
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Tunable constants
# ---------------------------------------------------------------------------

_COVERAGE_FLOOR: float = 60.0   # % — floor below which coverage-gated components are floored
_DIV_FULL_N: float = 12.0       # effective-N at which diversification = full 25 pts
_CONC_LOW: float = 40.0         # top-5 weight (%) at which concentration penalty starts
_CONC_HIGH: float = 90.0        # top-5 weight (%) at which concentration penalty is max
_VOL_CALM: float = 1.0          # daily vol (%) below which risk_posture = full 25 pts
_VOL_HOT: float = 4.0           # daily vol (%) at/above which risk_posture = 0
_LEVER_HEADROOM: float = 0.6    # only surface a "biggest lever" if the weakest scored
                                # component sits below 60% of its max (else already healthy)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _clamp(x: float, lo: float, hi: float) -> float:
    """Clamp x to [lo, hi]."""
    return max(lo, min(hi, x))


def _buckets_to_dict(buckets: list[dict]) -> dict[str, float]:
    """Convert [{label, weight_pct}, ...] → {label: weight_pct}. Missing labels default to 0."""
    result: dict[str, float] = {"high": 0.0, "mid": 0.0, "low": 0.0}
    for b in buckets:
        label = str(b.get("label", "")).lower()
        if label in result:
            result[label] = float(b.get("weight_pct", 0.0))
    return result


# ---------------------------------------------------------------------------
# Component calculators
# ---------------------------------------------------------------------------

def _component_diversification(div: dict) -> dict:
    """
    Diversification score — always fully covered (pure weights, no external data needed).

    score = min(25, effective_n / _DIV_FULL_N * 25)  [rounded]
    """
    eff = float(div.get("effective_n", 0.0))
    n_pos = int(div.get("n_positions", 0))
    score = round(min(25.0, eff / _DIV_FULL_N * 25.0))
    reason = f"{n_pos} names, effective {eff}"
    return {
        "key": "diversification",
        "score": score,
        "max": 25,
        "reason": reason,
        "coverage_pct": 100,
    }


def _component_concentration(div: dict) -> dict:
    """
    Concentration score — always fully covered (pure weights, no external data needed).

    frac = clamp((top5 - _CONC_LOW) / (_CONC_HIGH - _CONC_LOW), 0, 1)
    score = round(25 * (1 - frac))
    """
    top5 = float(div.get("top5_weight_pct", 50.0))
    frac = _clamp((top5 - _CONC_LOW) / (_CONC_HIGH - _CONC_LOW), 0.0, 1.0)
    score = round(25.0 * (1.0 - frac))
    reason = f"top-5 = {top5:.0f}%"
    return {
        "key": "concentration",
        "score": score,
        "max": 25,
        "reason": reason,
        "coverage_pct": 100,
    }


def _component_quality(quality_mix: dict) -> dict:
    """
    Quality score — coverage-gated.

    q = (high * 1.0 + mid * 0.5) / 100.0   (weights are % of classified set, sum≈100)
    score = round(25 * q)

    Floored to score=None when coverage_pct < _COVERAGE_FLOOR.
    """
    cov = float(quality_mix.get("coverage_pct", 0.0))
    buckets = quality_mix.get("buckets", [])
    bd = _buckets_to_dict(buckets)

    if cov < _COVERAGE_FLOOR:
        return {
            "key": "quality",
            "score": None,
            "max": 25,
            "reason": "not enough classified holdings",
            "coverage_pct": round(cov),
        }

    high = bd["high"]
    mid = bd["mid"]
    q = (high * 1.0 + mid * 0.5) / 100.0
    score = round(25.0 * q)
    reason = f"ROE mix over {cov:.0f}% classified"
    return {
        "key": "quality",
        "score": score,
        "max": 25,
        "reason": reason,
        "coverage_pct": round(cov),
    }


def _component_risk_posture(
    portfolio_daily_vol_pct: float | None,
    risk_coverage: dict,
) -> dict:
    """
    Risk posture score — coverage-gated.

    frac = clamp((vol - _VOL_CALM) / (_VOL_HOT - _VOL_CALM), 0, 1)
    score = round(25 * (1 - frac))

    Returns score=None when:
      - vol_coverage_pct < _COVERAGE_FLOOR, OR
      - portfolio_daily_vol_pct is None.
    """
    vol_cov = float(risk_coverage.get("vol_coverage_pct", 0.0))

    if vol_cov < _COVERAGE_FLOOR:
        return {
            "key": "risk_posture",
            "score": None,
            "max": 25,
            "reason": "not enough classified holdings",
            "coverage_pct": round(vol_cov),
        }

    if portfolio_daily_vol_pct is None:
        return {
            "key": "risk_posture",
            "score": None,
            "max": 25,
            "reason": "portfolio volatility not available",
            "coverage_pct": round(vol_cov),
        }

    vol = float(portfolio_daily_vol_pct)
    frac = _clamp((vol - _VOL_CALM) / (_VOL_HOT - _VOL_CALM), 0.0, 1.0)
    score = round(25.0 * (1.0 - frac))
    reason = f"daily vol {vol:.2f}%"
    return {
        "key": "risk_posture",
        "score": score,
        "max": 25,
        "reason": reason,
        "coverage_pct": round(vol_cov),
    }


# ---------------------------------------------------------------------------
# V6 — biggest lever (highest-impact component to improve)
# ---------------------------------------------------------------------------

def _biggest_lever(components: list[dict], div: dict, vol: float | None) -> dict | None:
    """The single highest-impact way to raise the score: the weakest *scored* component,
    surfaced as decision-support (names the structural lever, never an action on a security).

    Returns {key, text} or None when the weakest component is already strong
    (>= _LEVER_HEADROOM of its max) — a healthy portfolio has no meaningful lever."""
    scored = [c for c in components if c["score"] is not None]
    if not scored:
        return None
    weakest = min(scored, key=lambda c: c["score"] / c["max"])
    if weakest["score"] / weakest["max"] >= _LEVER_HEADROOM:
        return None

    key = weakest["key"]
    s = weakest["score"]
    if key == "concentration":
        top5 = float(div.get("top5_weight_pct", 0.0))
        text = (
            f"Concentration is your lowest component ({s}/25): the top 5 holdings are "
            f"{top5:.0f}% of the book. A more balanced spread across positions is the "
            f"single highest-impact lever on your score."
        )
    elif key == "diversification":
        eff = float(div.get("effective_n", 0.0))
        text = (
            f"Diversification is your lowest component ({s}/25): your holdings concentrate "
            f"into effectively {eff:g} names. Spreading weight across more positions is the "
            f"highest-impact lever."
        )
    elif key == "quality":
        text = (
            f"Quality is your lowest component ({s}/25): only a small share of the classified "
            f"book sits in high-ROE names — the biggest lever is a higher-quality tilt."
        )
    elif key == "risk_posture":
        v = f"{vol:.2f}%" if vol is not None else "elevated"
        text = (
            f"Risk posture is your lowest component ({s}/25): daily volatility is {v}. "
            f"Calmer, lower-volatility holdings would lift this component the most."
        )
    else:
        return None
    return {"key": key, "text": text}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_health_score(portfolio_metrics: dict) -> dict:
    """
    Transparent 0-100 portfolio health score built from 4 components × 25 points.

    Parameters
    ----------
    portfolio_metrics : dict
        Output from the portfolio decomposer.  Expected keys (all optional; missing
        data is handled defensively and never silently inflates/deflates the result):

        diversification : dict
            effective_n        (float)  — Herfindahl-equivalent number of positions
            n_positions        (int)    — raw position count
            top5_weight_pct    (float)  — weight of top-5 positions (%)
        quality_mix : dict
            buckets            (list)   — [{label: "high"|"mid"|"low", weight_pct: float}]
            coverage_pct       (float)  — % of portfolio classified by quality tier
        portfolio_daily_vol_pct : float | None
            Annualised-equivalent daily vol of the whole portfolio (%).
        risk_coverage : dict
            vol_coverage_pct   (float)  — % of portfolio included in vol estimate

    Returns
    -------
    dict with keys:
        score          : int    — 0-100 overall health (rescaled over scored components)
        components     : list   — 4 component dicts, each with:
                                    key, score (int|None), max (25), reason, coverage_pct
        coverage_pct   : int    — minimum coverage_pct across scored components
    """
    # --- safely extract top-level keys ---
    div: dict[str, Any] = portfolio_metrics.get("diversification") or {}
    quality_mix: dict[str, Any] = portfolio_metrics.get("quality_mix") or {}
    vol: float | None = portfolio_metrics.get("portfolio_daily_vol_pct")  # may be None
    risk_cov: dict[str, Any] = portfolio_metrics.get("risk_coverage") or {}

    # --- compute 4 components ---
    components = [
        _component_diversification(div),
        _component_concentration(div),
        _component_quality(quality_mix),
        _component_risk_posture(vol, risk_cov),
    ]

    # --- M1 aggregate: rescale over scored components only ---
    scored = [c for c in components if c["score"] is not None]

    if scored:
        total_scored = sum(c["score"] for c in scored)
        max_possible = 25 * len(scored)
        final = round(total_scored / max_possible * 100)
        # coverage_pct = minimum coverage among scored components
        coverage_pct = round(min(c["coverage_pct"] for c in scored))
    else:
        final = 0
        coverage_pct = 0

    return {
        "score": final,
        "components": components,
        "coverage_pct": coverage_pct,
        "biggest_lever": _biggest_lever(components, div, vol),
    }
