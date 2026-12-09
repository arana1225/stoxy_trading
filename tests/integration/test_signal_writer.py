"""Phase 1 — signal_writer integration tests.

Tests run on SQLite (default DATABASE_URL) using the real ORM and a real session.
They are idempotent: each test cleans up its rows in a finally block.

Covers:
  - write_technical_scores: upserts 5 rows with correct horizon in PK
  - write_technical_scores: idempotency (re-run produces same row count)
  - write_technical_scores: provenance fields all non-null
  - get_latest_scores: returns rows grouped by dimension_class
  - get_latest_scores: returns {} for unknown symbol
  - horizon is part of every written row's identity
"""
import datetime as dt
from unittest.mock import patch, MagicMock

import pytest

from services.db.session import SessionLocal
from services.db.models import SignalScore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TEST_SYMBOL = "RELIANCE"

def _make_factor_scores(symbol: str = _TEST_SYMBOL):
    """Return a fake FactorScores object matching the shape compute_factor_scores returns."""
    from services.signaling.factor_scores import FactorScores, FactorDimension
    return FactorScores(
        symbol=symbol,
        as_of="2026-06-06",
        factors=[
            FactorDimension("momentum",   7, "Momentum",   "21-day return in top 30%"),
            FactorDimension("trend",      6, "Trend",      "Price above 200-day MA"),
            FactorDimension("volatility", 5, "Volatility", "Average ATR for this universe"),
            FactorDimension("liquidity",  8, "Liquidity",  "Volume well above average"),
            FactorDimension("coverage",   9, "Coverage",   "Full feature coverage"),
        ],
    )


def _cleanup(symbol: str = _TEST_SYMBOL):
    db = SessionLocal()
    try:
        db.query(SignalScore).filter(SignalScore.symbol == symbol.upper()).delete()
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# write_technical_scores
# ---------------------------------------------------------------------------

class TestWriteTechnicalScores:
    def setup_method(self):
        _cleanup()

    def teardown_method(self):
        _cleanup()

    def test_returns_five_on_success(self):
        from services.signals.signal_writer import write_technical_scores
        with patch(
            "services.signals.signal_writer.compute_factor_scores",
            return_value=_make_factor_scores(),
        ):
            count = write_technical_scores(_TEST_SYMBOL)
        assert count == 5

    def test_rows_have_correct_horizon(self):
        from services.signals.signal_writer import write_technical_scores
        with patch(
            "services.signals.signal_writer.compute_factor_scores",
            return_value=_make_factor_scores(),
        ):
            write_technical_scores(_TEST_SYMBOL)

        db = SessionLocal()
        try:
            rows = db.query(SignalScore).filter(SignalScore.symbol == _TEST_SYMBOL).all()
            assert len(rows) == 5
            for row in rows:
                assert row.horizon == "21d", f"Expected horizon='21d', got '{row.horizon}' for {row.dimension}"
        finally:
            db.close()

    def test_provenance_fields_non_null(self):
        from services.signals.signal_writer import write_technical_scores
        with patch(
            "services.signals.signal_writer.compute_factor_scores",
            return_value=_make_factor_scores(),
        ):
            write_technical_scores(_TEST_SYMBOL)

        db = SessionLocal()
        try:
            rows = db.query(SignalScore).filter(SignalScore.symbol == _TEST_SYMBOL).all()
            for row in rows:
                assert row.source_feature, f"source_feature null for {row.dimension}"
                assert row.computed_method, f"computed_method null for {row.dimension}"
                assert row.computed_at is not None, f"computed_at null for {row.dimension}"
                assert row.dimension_class == "technical"
        finally:
            db.close()

    def test_idempotent_re_run(self):
        """Running twice for same (symbol, as_of) produces exactly 5 rows, not 10."""
        from services.signals.signal_writer import write_technical_scores
        fake = _make_factor_scores()
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=fake):
            write_technical_scores(_TEST_SYMBOL)
            count2 = write_technical_scores(_TEST_SYMBOL)

        assert count2 == 5
        db = SessionLocal()
        try:
            total = db.query(SignalScore).filter(SignalScore.symbol == _TEST_SYMBOL).count()
            assert total == 5
        finally:
            db.close()

    def test_returns_zero_when_no_data(self):
        from services.signals.signal_writer import write_technical_scores
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=None):
            count = write_technical_scores(_TEST_SYMBOL)
        assert count == 0

    def test_pk_includes_horizon(self):
        """The stored row is retrievable by the full (symbol, as_of, dimension, horizon) PK."""
        from services.signals.signal_writer import write_technical_scores
        with patch(
            "services.signals.signal_writer.compute_factor_scores",
            return_value=_make_factor_scores(),
        ):
            write_technical_scores(_TEST_SYMBOL)

        db = SessionLocal()
        try:
            row = db.get(SignalScore, {
                "symbol": _TEST_SYMBOL,
                "as_of": "2026-06-06",
                "dimension": "momentum",
                "horizon": "21d",
            })
            assert row is not None
            assert row.score == 7
        finally:
            db.close()


# ---------------------------------------------------------------------------
# get_latest_scores
# ---------------------------------------------------------------------------

class TestGetLatestScores:
    def setup_method(self):
        _cleanup()

    def teardown_method(self):
        _cleanup()

    def test_returns_empty_for_unknown_symbol(self):
        from services.signals.signal_writer import get_latest_scores
        result = get_latest_scores("NOSUCHSYM_XYZ")
        assert result == {}

    def test_returns_grouped_by_dimension_class(self):
        from services.signals.signal_writer import write_technical_scores, get_latest_scores
        with patch(
            "services.signals.signal_writer.compute_factor_scores",
            return_value=_make_factor_scores(),
        ):
            write_technical_scores(_TEST_SYMBOL)

        result = get_latest_scores(_TEST_SYMBOL)
        assert "technical" in result
        assert len(result["technical"]) == 5

    def test_each_entry_has_horizon(self):
        from services.signals.signal_writer import write_technical_scores, get_latest_scores
        with patch(
            "services.signals.signal_writer.compute_factor_scores",
            return_value=_make_factor_scores(),
        ):
            write_technical_scores(_TEST_SYMBOL)

        result = get_latest_scores(_TEST_SYMBOL)
        for entry in result.get("technical", []):
            assert "horizon" in entry
            assert entry["horizon"] == "21d"

    def test_returns_only_freshest_as_of(self):
        """If two rows exist for same (dim, horizon) different as_of, only latest is returned."""
        from services.signals.signal_writer import write_technical_scores, get_latest_scores
        from services.signaling.factor_scores import FactorScores, FactorDimension

        older = FactorScores(
            symbol=_TEST_SYMBOL,
            as_of="2026-06-05",
            factors=[FactorDimension("momentum", 3, "Momentum", "old")],
        )
        newer = FactorScores(
            symbol=_TEST_SYMBOL,
            as_of="2026-06-06",
            factors=[FactorDimension("momentum", 8, "Momentum", "new")],
        )
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=older):
            write_technical_scores(_TEST_SYMBOL)
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=newer):
            write_technical_scores(_TEST_SYMBOL)

        result = get_latest_scores(_TEST_SYMBOL)
        momentum_rows = [e for e in result.get("technical", []) if e["dimension"] == "momentum"]
        assert len(momentum_rows) == 1
        assert momentum_rows[0]["score"] == 8  # newer wins
        assert momentum_rows[0]["as_of"] == "2026-06-06"
