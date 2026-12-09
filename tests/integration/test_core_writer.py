"""Phase 1 — core_writer integration tests.

Tests run on SQLite (default DATABASE_URL) using the real ORM.
Each test cleans up its rows in a finally block.

Covers:
  - compute_core_signals: returns list of CoreSignalRow with correct shape
  - compute_core_signals: all rows have non-empty provenance fields
  - compute_core_signals: horizons span expected set
  - write_core_scores: upserts rows with dimension_class='core'
  - write_core_scores: idempotency (re-run same count)
  - write_core_scores: returns 0 when symbol unknown
"""
import pytest
from unittest.mock import patch

from services.db.session import SessionLocal
from services.db.models import SignalScore
from services.signals.core_writer import CoreSignalRow

_TEST_SYMBOL = "RELIANCE"
_HORIZONS = {"1d", "5d", "21d", "63d"}


def _cleanup(symbol: str = _TEST_SYMBOL):
    db = SessionLocal()
    try:
        db.query(SignalScore).filter(
            SignalScore.symbol == symbol.upper(),
            SignalScore.dimension_class == "core",
        ).delete()
        db.commit()
    finally:
        db.close()


def _fake_rows(symbol: str = _TEST_SYMBOL) -> list[CoreSignalRow]:
    rows = []
    for dim in ("momentum", "valuation", "quality", "sentiment", "insider"):
        for h in ("1d", "5d", "21d", "63d"):
            rows.append(CoreSignalRow(
                symbol=symbol.upper(),
                as_of="2026-06-06",
                dimension=dim,
                horizon=h,
                score=5,
                confidence=0.8 if dim == "sentiment" else None,
                label=dim.capitalize(),
                description=f"{dim} reading for {h}",
                source_feature=f"feat_{dim}",
                computed_method="test_method",
            ))
    return rows


class TestComputeCoreSignals:
    def test_returns_list_for_known_symbol(self):
        from services.signals.core_writer import compute_core_signals
        rows = compute_core_signals(_TEST_SYMBOL)
        # May be None if feature file is missing in test env; skip in that case
        if rows is None:
            pytest.skip("Feature parquet not available in test env")
        assert isinstance(rows, list)
        assert len(rows) > 0

    def test_provenance_fields_non_null(self):
        from services.signals.core_writer import compute_core_signals
        rows = compute_core_signals(_TEST_SYMBOL)
        if rows is None:
            pytest.skip("Feature parquet not available")
        for r in rows:
            assert r.source_feature, f"source_feature empty for {r.dimension}/{r.horizon}"
            assert r.computed_method, f"computed_method empty for {r.dimension}/{r.horizon}"
            assert r.as_of, f"as_of empty for {r.dimension}/{r.horizon}"
            assert r.symbol == _TEST_SYMBOL.upper()

    def test_scores_in_0_10_range(self):
        from services.signals.core_writer import compute_core_signals
        rows = compute_core_signals(_TEST_SYMBOL)
        if rows is None:
            pytest.skip("Feature parquet not available")
        for r in rows:
            assert 0 <= r.score <= 10, f"Score {r.score} out of range for {r.dimension}/{r.horizon}"

    def test_horizons_present(self):
        from services.signals.core_writer import compute_core_signals
        rows = compute_core_signals(_TEST_SYMBOL)
        if rows is None:
            pytest.skip("Feature parquet not available")
        found_horizons = {r.horizon for r in rows}
        # At least some horizons must be present
        assert found_horizons & _HORIZONS, f"No expected horizons in {found_horizons}"

    def test_returns_none_for_unknown_symbol(self):
        from services.signals.core_writer import compute_core_signals
        result = compute_core_signals("NOSUCHSYM_XYZ99")
        assert result is None


class TestWriteCoreScores:
    def setup_method(self):
        _cleanup()

    def teardown_method(self):
        _cleanup()

    def test_writes_rows_with_core_class(self):
        from services.signals.core_writer import write_core_scores
        with patch("services.signals.core_writer.compute_core_signals", return_value=_fake_rows()):
            count = write_core_scores(_TEST_SYMBOL)
        assert count == 20  # 5 dims × 4 horizons

        db = SessionLocal()
        try:
            rows = db.query(SignalScore).filter(
                SignalScore.symbol == _TEST_SYMBOL,
                SignalScore.dimension_class == "core",
            ).all()
            assert len(rows) == 20
            for row in rows:
                assert row.horizon in _HORIZONS
        finally:
            db.close()

    def test_idempotent(self):
        from services.signals.core_writer import write_core_scores
        fake = _fake_rows()
        with patch("services.signals.core_writer.compute_core_signals", return_value=fake):
            write_core_scores(_TEST_SYMBOL)
            count2 = write_core_scores(_TEST_SYMBOL)
        assert count2 == 20

        db = SessionLocal()
        try:
            total = db.query(SignalScore).filter(
                SignalScore.symbol == _TEST_SYMBOL,
                SignalScore.dimension_class == "core",
            ).count()
            assert total == 20
        finally:
            db.close()

    def test_returns_zero_on_no_data(self):
        from services.signals.core_writer import write_core_scores
        with patch("services.signals.core_writer.compute_core_signals", return_value=None):
            count = write_core_scores(_TEST_SYMBOL)
        assert count == 0

    def test_pk_lookup_correct(self):
        from services.signals.core_writer import write_core_scores
        with patch("services.signals.core_writer.compute_core_signals", return_value=_fake_rows()):
            write_core_scores(_TEST_SYMBOL)

        db = SessionLocal()
        try:
            row = db.get(SignalScore, {
                "symbol": _TEST_SYMBOL,
                "as_of": "2026-06-06",
                "dimension": "sentiment",
                "horizon": "21d",
            })
            assert row is not None
            assert row.dimension_class == "core"
            assert row.confidence == pytest.approx(0.8)
        finally:
            db.close()
