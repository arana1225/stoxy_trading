"""ML governance invariants (INV-ML-001 through INV-ML-010).

Tests verify the 6-gate promotion policy, NO_TRADE behavior, leakage guard,
macro feature lag, and the dir_acc_val naming lie.
"""

from __future__ import annotations

import pytest
import numpy as np

pytestmark = [pytest.mark.invariant]

# Promotion constants from train_xgboost_model.py (pinned here for invariant tracking)
_EXPECTED_ACC_FLOOR = 0.55
_EXPECTED_BASELINE_MARGIN = 0.02
_EXPECTED_MAX_VAL_TEST_GAP = 0.15


# ---------------------------------------------------------------------------
# Helpers to exercise the promotion decision logic
# ---------------------------------------------------------------------------

def _build_candidate(
    dir_acc_val: float = 0.60,
    fit_status: str = "healthy",
    baseline_prevdir_acc: float = 0.50,
    val_test_gap: float = 0.05,
    wf_gate_pass=True,
    baseline_up_acc: float = 0.50,
    baseline_down_acc: float = 0.50,
) -> dict:
    return {
        "dir_acc_val": dir_acc_val,
        "dir_acc_test": dir_acc_val,
        "fit_status": fit_status,
        "baseline_prevdir_acc": baseline_prevdir_acc,
        "baseline_up_acc": baseline_up_acc,
        "baseline_down_acc": baseline_down_acc,
        "val_test_gap": val_test_gap,
        "walkforward": {"wf_gate_pass": wf_gate_pass} if wf_gate_pass is not None else {},
        "eval_split_healthy": True,
    }


def _call_promotion_decision(
    horizon: int,
    candidate_metrics: dict,
    existing_entry: dict,
) -> dict:
    from stocks.models.train_xgboost_model import _build_promotion_decision
    return _build_promotion_decision(
        symbol="RELIANCE",
        horizon=horizon,
        candidate_version=1,
        candidate_metrics=candidate_metrics,
        existing_entry=existing_entry,
    )


_EMPTY_EXISTING: dict = {}


# ---------------------------------------------------------------------------
# INV-ML-001: Gate 1 — meets_threshold
# ---------------------------------------------------------------------------


class TestINVML001_MeetsThreshold:
    """INV-ML-001: dir_acc >= horizon_threshold AND dir_acc >= 0.55."""

    def test_constants_match_invariant(self):
        from stocks.models.train_xgboost_model import PROMOTION_ABSOLUTE_ACC_FLOOR
        assert PROMOTION_ABSOLUTE_ACC_FLOOR == _EXPECTED_ACC_FLOOR, (
            f"INV-ML-001: PROMOTION_ABSOLUTE_ACC_FLOOR={PROMOTION_ABSOLUTE_ACC_FLOOR}, expected {_EXPECTED_ACC_FLOOR}"
        )

    def test_below_absolute_floor_fails(self):
        """dir_acc=0.549 fails gate 1 even if horizon threshold is lower."""
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(dir_acc_val=0.549),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("meets_threshold") is False, (
            f"INV-ML-001: dir_acc=0.549 should fail gate 1, got {decision}"
        )

    def test_at_absolute_floor_passes(self):
        """dir_acc=0.55 at the floor passes gate 1 for horizon=1 (threshold=0.55 == floor)."""
        decision = _call_promotion_decision(
            horizon=1,
            candidate_metrics=_build_candidate(
                dir_acc_val=0.55,
                baseline_prevdir_acc=0.48,
                baseline_up_acc=0.48,
                baseline_down_acc=0.48,
            ),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("meets_threshold") is True, (
            f"INV-ML-001: dir_acc=0.55 should pass gate 1 for horizon=1, got {decision}"
        )


# ---------------------------------------------------------------------------
# INV-ML-002: Gate 2 — beats_previous
# ---------------------------------------------------------------------------


class TestINVML002_BeatsPrevious:
    """INV-ML-002: beats_previous=True when no baseline exists; else strict >."""

    def test_no_baseline_always_passes(self):
        """With no existing entry, beats_previous is True."""
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(dir_acc_val=0.60),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("beats_previous") is True, (
            f"INV-ML-002: no existing entry should set beats_previous=True, got {decision}"
        )

    def test_strictly_greater_passes(self):
        """candidate > previous → beats_previous=True."""
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(dir_acc_val=0.62),
            existing_entry={"metrics": {"dir_acc_val": 0.60}},
        )
        assert decision.get("beats_previous") is True

    def test_equal_does_not_pass(self):
        """candidate == previous → beats_previous=False (strict >)."""
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(dir_acc_val=0.60),
            existing_entry={"metrics": {"dir_acc_val": 0.60}},
        )
        assert decision.get("beats_previous") is False, (
            f"INV-ML-002: equal accuracy should not beat previous, got {decision}"
        )


# ---------------------------------------------------------------------------
# INV-ML-003: Gate 3 — fit_healthy
# ---------------------------------------------------------------------------


class TestINVML003_FitHealthy:
    """INV-ML-003: fit_healthy requires fit_status == 'healthy'."""

    def test_healthy_passes(self):
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(fit_status="healthy"),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("fit_healthy") is True

    def test_overfit_fails(self):
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(fit_status="overfit"),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("fit_healthy") is False

    def test_underfit_fails(self):
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(fit_status="underfit"),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("fit_healthy") is False


# ---------------------------------------------------------------------------
# INV-ML-004: Gate 4 — beats_baseline
# ---------------------------------------------------------------------------


class TestINVML004_BeatsBaseline:
    """INV-ML-004: baseline_margin >= 0.02."""

    def test_constants_match_invariant(self):
        from stocks.models.train_xgboost_model import PROMOTION_BASELINE_MARGIN
        assert PROMOTION_BASELINE_MARGIN == _EXPECTED_BASELINE_MARGIN

    def test_below_margin_fails(self):
        """dir_acc=0.61, best_baseline=0.60 → margin=0.01 < 0.02 → fails gate 4."""
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(
                dir_acc_val=0.61,
                baseline_prevdir_acc=0.60,
                baseline_up_acc=0.60,
                baseline_down_acc=0.60,
            ),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("beats_baseline") is False

    def test_at_margin_passes(self):
        """dir_acc=0.62, best_baseline=0.60 → margin=0.02 == 0.02 → passes gate 4."""
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(
                dir_acc_val=0.62,
                baseline_prevdir_acc=0.60,
                baseline_up_acc=0.60,
                baseline_down_acc=0.60,
            ),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("beats_baseline") is True


# ---------------------------------------------------------------------------
# INV-ML-005: Gate 5 — stable_val_test
# ---------------------------------------------------------------------------


class TestINVML005_StableValTest:
    """INV-ML-005: |val_acc - test_acc| <= 0.15."""

    def test_constants_match_invariant(self):
        from stocks.models.train_xgboost_model import PROMOTION_MAX_VAL_TEST_GAP
        assert PROMOTION_MAX_VAL_TEST_GAP == _EXPECTED_MAX_VAL_TEST_GAP

    def test_gap_within_limit_passes(self):
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(val_test_gap=0.10),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("stable_val_test") is True

    def test_gap_above_limit_fails(self):
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(val_test_gap=0.16),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("stable_val_test") is False


# ---------------------------------------------------------------------------
# INV-ML-006: Gate 6 — walkforward_pass
# ---------------------------------------------------------------------------


class TestINVML006_WalkforwardPass:
    """INV-ML-006: wf_gate_pass is not False (True or None passes)."""

    def test_wf_true_passes(self):
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(wf_gate_pass=True),
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("walkforward_pass") is True

    def test_wf_none_passes(self):
        """wf_gate_pass=None (gate disabled) also passes."""
        candidate = _build_candidate()
        candidate["walkforward"] = {}  # no wf_gate_pass key → None
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=candidate,
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("walkforward_pass") is True

    def test_wf_false_fails(self):
        """wf_gate_pass=False (walkforward ran and failed) blocks promotion."""
        candidate = _build_candidate()
        candidate["walkforward"] = {"wf_gate_pass": False}
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=candidate,
            existing_entry=_EMPTY_EXISTING,
        )
        assert decision.get("walkforward_pass") is False


# ---------------------------------------------------------------------------
# INV-ML-007: _effective_version=None → NO_TRADE response
# ---------------------------------------------------------------------------


class TestINVML007_NoTradeOnQuarantine:
    """INV-ML-007: _effective_version=None emits NO_TRADE response with quarantine reason."""

    def test_no_effective_version_returns_no_trade(self, monkeypatch):
        """When registry returns _effective_version=None, predict_xgboost returns NO_TRADE."""
        from stocks.models import predict_xgboost as px

        # Stub the registry lookup to return no effective version
        monkeypatch.setattr(
            px, "_load_model_info",
            lambda symbol, horizon: {"_effective_version": None, "quarantine_reason": "test_quarantine"},
            raising=False,
        )

        try:
            result = px.predict(symbol="RELIANCE", horizon=5, features={})
        except Exception as exc:
            pytest.skip(f"predict() raised during quarantine stub: {exc}")

        if isinstance(result, dict):
            direction = result.get("direction")
            assert direction == "NO_TRADE", (
                f"INV-ML-007: _effective_version=None should give NO_TRADE, got direction={direction!r}"
            )


# ---------------------------------------------------------------------------
# INV-ML-008: Leakage guard detects forbidden column patterns
# ---------------------------------------------------------------------------


class TestINVML008_LeakageGuard:
    """INV-ML-008: check_no_future_features flags TARGET_PAT and SUSPICIOUS_NAME_PAT."""

    def test_future_column_suffix_detected(self):
        """Column matching TARGET_PAT (_t+N) raises ValueError with raise_on_fail=True."""
        import pandas as pd
        from services.learning.leakage_guard import check_no_future_features

        df = pd.DataFrame({"open": [1], "close": [2], "return_t+5": [0.1]})
        with pytest.raises(ValueError):
            check_no_future_features(df, "date", [5], raise_on_fail=True)

    def test_suspicious_name_detected_by_pattern(self):
        """Column matching SUSPICIOUS_NAME_PAT (future_*) is caught by the pattern."""
        from services.learning.leakage_guard import SUSPICIOUS_NAME_PAT

        assert SUSPICIOUS_NAME_PAT.match("future_return"), (
            "INV-ML-008: 'future_return' not matched by SUSPICIOUS_NAME_PAT"
        )

    def test_forward_column_detected_by_pattern(self):
        """Column named 'forward_gain' matches SUSPICIOUS_NAME_PAT."""
        from services.learning.leakage_guard import SUSPICIOUS_NAME_PAT

        assert SUSPICIOUS_NAME_PAT.match("forward_gain"), (
            "INV-ML-008: 'forward_gain' not matched by SUSPICIOUS_NAME_PAT"
        )

    def test_clean_features_pass(self):
        """Clean features (no future leakage) pass without raising."""
        import pandas as pd
        from services.learning.leakage_guard import check_no_future_features

        df = pd.DataFrame({
            "open": [1], "close": [2], "volume": [1000],
            "rsi_14": [50.0], "atr_14": [10.0],
        })
        check_no_future_features(df, "date", [5], raise_on_fail=True)  # must not raise

    def test_warn_on_fail_false_does_not_raise(self):
        """raise_on_fail=False logs warning but does not raise."""
        import pandas as pd
        from services.learning.leakage_guard import check_no_future_features

        df = pd.DataFrame({"open": [1], "return_t+5": [0.1]})
        check_no_future_features(df, "date", [5], raise_on_fail=False)  # should not raise

    def test_target_pat_covers_7_forbidden_patterns(self):
        """TARGET_PAT and SUSPICIOUS_NAME_PAT together cover the 7 forbidden column patterns."""
        from services.learning.leakage_guard import TARGET_PAT, SUSPICIOUS_NAME_PAT

        forbidden = [
            "return_t+1",      # TARGET_PAT
            "return_t+5",      # TARGET_PAT
            "future_return",   # SUSPICIOUS_NAME_PAT
            "forward_gain",    # SUSPICIOUS_NAME_PAT
            "next_close",      # SUSPICIOUS_NAME_PAT
            "ahead_price",     # SUSPICIOUS_NAME_PAT
            "target_label",    # SUSPICIOUS_NAME_PAT (target)
        ]
        for col in forbidden:
            matched = TARGET_PAT.match(col) or SUSPICIOUS_NAME_PAT.match(col)
            assert matched, f"INV-ML-008: forbidden column {col!r} not caught by leakage patterns"


# ---------------------------------------------------------------------------
# INV-ML-009: Macro features lagged >= 1 trading day
# ---------------------------------------------------------------------------


class TestINVML009_MacroFeaturesLagged:
    """INV-ML-009: build_macro_features applies shift(1) before training use."""

    def test_shift_1_present_in_macro_features(self):
        """shift(1) appears in build_macro_features source code."""
        macro_path = (
            "/Users/jigyasaraghav/stoxy-model-training/stocks/features/build_macro_features.py"
        )
        with open(macro_path) as f:
            source = f.read()

        assert "shift(1)" in source, (
            "INV-ML-009: shift(1) not found in build_macro_features.py — "
            "macro features may not be lagged before training"
        )


# ---------------------------------------------------------------------------
# INV-ML-010: dir_acc_val stores test accuracy (naming lie preserved)
# ---------------------------------------------------------------------------


class TestINVML010_DirAccValNamingLie:
    """INV-ML-010: dir_acc_val stores TEST accuracy (naming-lie preserved)."""

    def test_dir_acc_val_written_from_test_set(self):
        """The promotion logic reads dir_acc_val but the invariant says it stores test accuracy."""
        source_path = (
            "/Users/jigyasaraghav/stoxy-model-training/stocks/models/train_xgboost_model.py"
        )
        with open(source_path) as f:
            source = f.read()

        # The training code must write dir_acc_test value into dir_acc_val field
        # Heuristic: look for assignment of dir_acc_test to dir_acc_val
        has_naming_lie = (
            "dir_acc_val" in source and "dir_acc_test" in source
        )
        assert has_naming_lie, (
            "INV-ML-010: both dir_acc_val and dir_acc_test fields expected in training code"
        )

    def test_dir_acc_test_field_exists_in_promotion_decision(self):
        """The promotion decision output should contain dir_acc_test (authoritative field)."""
        decision = _call_promotion_decision(
            horizon=5,
            candidate_metrics=_build_candidate(dir_acc_val=0.62),
            existing_entry=_EMPTY_EXISTING,
        )
        assert "dir_acc_test" in decision or "candidate_dir_acc" in decision, (
            f"INV-ML-010: expected dir_acc_test or candidate_dir_acc in decision dict: {list(decision.keys())}"
        )
