"""Tests for services/portfolio/health_score.py — written FIRST (TDD)."""
import pytest
from services.portfolio.health_score import compute_health_score


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_metrics(
    effective_n=10.0,
    n_positions=10,
    top5_weight_pct=50.0,
    quality_buckets=None,
    quality_cov=80.0,
    vol=1.5,
    vol_cov=90.0,
):
    if quality_buckets is None:
        quality_buckets = [
            {"label": "high", "weight_pct": 50},
            {"label": "mid", "weight_pct": 30},
            {"label": "low", "weight_pct": 20},
        ]
    return {
        "diversification": {
            "effective_n": effective_n,
            "n_positions": n_positions,
            "top5_weight_pct": top5_weight_pct,
        },
        "quality_mix": {
            "buckets": quality_buckets,
            "coverage_pct": quality_cov,
        },
        "portfolio_daily_vol_pct": vol,
        "risk_coverage": {
            "vol_coverage_pct": vol_cov,
        },
    }


# ---------------------------------------------------------------------------
# 1. Bounded: 0 <= score <= 100 across several inputs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("metrics", [
    _make_metrics(),
    _make_metrics(effective_n=1.0, n_positions=1, top5_weight_pct=99.0, quality_cov=100.0,
                  quality_buckets=[{"label": "low", "weight_pct": 100}], vol=5.0, vol_cov=100.0),
    _make_metrics(effective_n=20.0, n_positions=20, top5_weight_pct=10.0, quality_cov=100.0,
                  quality_buckets=[{"label": "high", "weight_pct": 100}], vol=0.3, vol_cov=100.0),
    {},  # fully absent
])
def test_score_bounded(metrics):
    result = compute_health_score(metrics)
    assert isinstance(result["score"], int)
    assert 0 <= result["score"] <= 100


# ---------------------------------------------------------------------------
# 2. Diversified portfolio → high score (≥70)
# ---------------------------------------------------------------------------

def test_diversified_portfolio_high_score():
    metrics = _make_metrics(
        effective_n=15.0,
        n_positions=15,
        top5_weight_pct=30.0,
        quality_buckets=[
            {"label": "high", "weight_pct": 80},
            {"label": "mid", "weight_pct": 10},
            {"label": "low", "weight_pct": 10},
        ],
        quality_cov=100.0,
        vol=0.9,
        vol_cov=100.0,
    )
    result = compute_health_score(metrics)
    assert result["score"] >= 70, f"Expected ≥70, got {result['score']}"


# ---------------------------------------------------------------------------
# 3. Concentrated / low-quality / high-vol portfolio → low score (≤35)
# ---------------------------------------------------------------------------

def test_concentrated_portfolio_low_score():
    metrics = _make_metrics(
        effective_n=1.2,
        n_positions=2,
        top5_weight_pct=92.0,
        quality_buckets=[
            {"label": "low", "weight_pct": 100},
        ],
        quality_cov=100.0,
        vol=3.8,
        vol_cov=100.0,
    )
    result = compute_health_score(metrics)
    assert result["score"] <= 35, f"Expected ≤35, got {result['score']}"


# ---------------------------------------------------------------------------
# 4. M1 floor: quality coverage_pct=30 → quality component score is None,
#    reason contains "not enough", overall score is still a valid int
# ---------------------------------------------------------------------------

def test_m1_floor_quality_component():
    metrics = _make_metrics(
        quality_cov=30.0,  # below _COVERAGE_FLOOR=60
        quality_buckets=[
            {"label": "high", "weight_pct": 100},
        ],
    )
    result = compute_health_score(metrics)

    # Find quality component
    quality_comp = next(c for c in result["components"] if c["key"] == "quality")
    assert quality_comp["score"] is None, "Quality score should be None when coverage < floor"
    assert "not enough" in quality_comp["reason"].lower(), (
        f"Reason should mention 'not enough', got: {quality_comp['reason']}"
    )

    # Overall score must still be a valid int in [0, 100]
    assert isinstance(result["score"], int)
    assert 0 <= result["score"] <= 100


# ---------------------------------------------------------------------------
# 5. Monotonic concentration: higher top5 weight → lower or equal concentration score
# ---------------------------------------------------------------------------

def test_monotonic_concentration():
    base = _make_metrics()

    low_conc = _make_metrics(top5_weight_pct=45.0)
    high_conc = _make_metrics(top5_weight_pct=90.0)

    result_low = compute_health_score(low_conc)
    result_high = compute_health_score(high_conc)

    conc_low = next(c for c in result_low["components"] if c["key"] == "concentration")
    conc_high = next(c for c in result_high["components"] if c["key"] == "concentration")

    assert conc_high["score"] <= conc_low["score"], (
        f"top5=90 should give ≤ concentration score than top5=45; "
        f"got {conc_high['score']} vs {conc_low['score']}"
    )


# ---------------------------------------------------------------------------
# 6. Absent keys: compute_health_score({}) does not raise, returns valid dict
# ---------------------------------------------------------------------------

def test_absent_keys_no_raise():
    result = compute_health_score({})
    assert isinstance(result, dict)
    assert "score" in result
    assert "components" in result
    assert "coverage_pct" in result
    assert isinstance(result["score"], int)
    assert 0 <= result["score"] <= 100
    assert isinstance(result["components"], list)
    assert len(result["components"]) == 4


# ---------------------------------------------------------------------------
# 7. Component structure invariants
# ---------------------------------------------------------------------------

def test_component_structure():
    result = compute_health_score(_make_metrics())
    assert len(result["components"]) == 4
    keys = {c["key"] for c in result["components"]}
    assert keys == {"diversification", "concentration", "quality", "risk_posture"}

    for comp in result["components"]:
        assert comp["max"] == 25
        assert "reason" in comp
        assert "coverage_pct" in comp
        if comp["score"] is not None:
            assert 0 <= comp["score"] <= 25


# ---------------------------------------------------------------------------
# 8. M1 floor: risk_posture coverage < floor → score None
# ---------------------------------------------------------------------------

def test_m1_floor_risk_posture():
    metrics = _make_metrics(vol_cov=20.0)  # below _COVERAGE_FLOOR=60
    result = compute_health_score(metrics)
    risk_comp = next(c for c in result["components"] if c["key"] == "risk_posture")
    assert risk_comp["score"] is None
    assert "not enough" in risk_comp["reason"].lower()


# ---------------------------------------------------------------------------
# 9. vol=None → risk_posture score None
# ---------------------------------------------------------------------------

def test_vol_none_risk_posture_none():
    metrics = _make_metrics(vol=None, vol_cov=100.0)
    result = compute_health_score(metrics)
    risk_comp = next(c for c in result["components"] if c["key"] == "risk_posture")
    assert risk_comp["score"] is None


# ---------------------------------------------------------------------------
# 10. Aggregate rescaling: if 2 components scored, rescales over 50 points
# ---------------------------------------------------------------------------

def test_aggregate_rescaling_excludes_floored_components():
    # Floor both coverage-dependent components
    metrics = _make_metrics(quality_cov=10.0, vol_cov=10.0)
    result = compute_health_score(metrics)

    div_comp = next(c for c in result["components"] if c["key"] == "diversification")
    conc_comp = next(c for c in result["components"] if c["key"] == "concentration")

    # Only 2 scored components; rescale over 50 total max
    expected_score = round((div_comp["score"] + conc_comp["score"]) / 50 * 100)
    assert result["score"] == expected_score


# ---------------------------------------------------------------------------
# V6 — "biggest lever": the single highest-impact component to improve, surfaced
# as decision-support (no BUY/SELL/HOLD). None when the portfolio is already healthy.
# ---------------------------------------------------------------------------

def test_biggest_lever_flags_weakest_component():
    # top-5 = 85% and effective 4 names → concentration is the weakest scored component
    m = _make_metrics(effective_n=4.0, n_positions=27, top5_weight_pct=85.0)
    res = compute_health_score(m)
    lever = res["biggest_lever"]
    assert lever is not None
    assert lever["key"] in ("concentration", "diversification")
    assert isinstance(lever["text"], str) and lever["text"]
    # decision-support, never an imperative on a security
    for w in ("buy", "sell", "hold"):
        assert w not in lever["text"].lower().split(), lever["text"]


def test_biggest_lever_none_when_healthy():
    m = _make_metrics(
        effective_n=15.0, n_positions=20, top5_weight_pct=35.0,
        quality_buckets=[{"label": "high", "weight_pct": 100}], quality_cov=90.0,
        vol=0.8, vol_cov=90.0,
    )
    res = compute_health_score(m)
    assert res["biggest_lever"] is None  # all components strong → no meaningful lever


def test_biggest_lever_present_in_output_shape():
    res = compute_health_score(_make_metrics())
    assert "biggest_lever" in res  # key always present (value may be None)
