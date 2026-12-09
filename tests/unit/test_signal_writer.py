"""Phase 1 — signal_writer.py unit tests (TDD RED phase).

Tests verify:
  - write_technical_scores() pulls from compute_factor_scores() and persists rows
  - write_technical_scores() is idempotent (re-run replaces, not duplicates)
  - write_technical_scores() returns 0 gracefully when factor data unavailable
  - get_latest_scores() returns all dimensions for a symbol grouped by class
  - get_latest_scores() returns empty list when symbol has no rows
"""
from __future__ import annotations

import datetime as dt
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.db.session import Base


@pytest.fixture()
def mem_db():
    """In-memory SQLite with schema, yields (engine, Session class)."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    yield engine, Session
    engine.dispose()


def _make_factor_scores(symbol: str, as_of: str):
    """Build a synthetic FactorScores object matching compute_factor_scores() shape."""
    from services.signaling.factor_scores import FactorScores, FactorDimension

    return FactorScores(
        symbol=symbol,
        as_of=as_of,
        factors=[
            FactorDimension(name="momentum", score=7, label="Momentum",
                            description="1-month return 70th pct"),
            FactorDimension(name="trend", score=6, label="Trend",
                            description="Price above MA"),
            FactorDimension(name="volatility", score=5, label="Volatility (stability)",
                            description="Moderate ATR"),
            FactorDimension(name="liquidity", score=4, label="Liquidity",
                            description="Volume below average"),
            FactorDimension(name="coverage", score=9, label="Data Coverage",
                            description="Full coverage"),
        ],
    )


class TestWriteTechnicalScores:
    def test_writes_five_technical_rows(self, mem_db):
        """write_technical_scores() must persist all 5 technical dims to signal_scores."""
        from services.signals.signal_writer import write_technical_scores
        from services.db.models import SignalScore

        _, Session = mem_db
        db = Session()

        fake_scores = _make_factor_scores("RELIANCE", "2026-06-05")
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=fake_scores):
            count = write_technical_scores("RELIANCE", db=db)

        assert count == 5
        rows = db.query(SignalScore).filter_by(symbol="RELIANCE").all()
        assert len(rows) == 5
        dims = {r.dimension for r in rows}
        assert dims == {"momentum", "trend", "volatility", "liquidity", "coverage"}
        db.close()

    def test_all_rows_have_technical_class(self, mem_db):
        """All rows written by write_technical_scores() must have dimension_class='technical'."""
        from services.signals.signal_writer import write_technical_scores
        from services.db.models import SignalScore

        _, Session = mem_db
        db = Session()

        fake_scores = _make_factor_scores("TCS", "2026-06-05")
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=fake_scores):
            write_technical_scores("TCS", db=db)

        rows = db.query(SignalScore).filter_by(symbol="TCS").all()
        assert all(r.dimension_class == "technical" for r in rows)
        db.close()

    def test_scores_have_provenance(self, mem_db):
        """Every written row must have non-empty source_feature and computed_method."""
        from services.signals.signal_writer import write_technical_scores
        from services.db.models import SignalScore

        _, Session = mem_db
        db = Session()

        fake_scores = _make_factor_scores("HDFCBANK", "2026-06-05")
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=fake_scores):
            write_technical_scores("HDFCBANK", db=db)

        rows = db.query(SignalScore).filter_by(symbol="HDFCBANK").all()
        for row in rows:
            assert row.source_feature, f"source_feature empty for dimension={row.dimension}"
            assert row.computed_method, f"computed_method empty for dimension={row.dimension}"
        db.close()

    def test_is_idempotent(self, mem_db):
        """Running write_technical_scores() twice must not duplicate rows."""
        from services.signals.signal_writer import write_technical_scores
        from services.db.models import SignalScore

        _, Session = mem_db
        db = Session()

        fake_scores = _make_factor_scores("ICICIBANK", "2026-06-05")
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=fake_scores):
            write_technical_scores("ICICIBANK", db=db)
            write_technical_scores("ICICIBANK", db=db)

        rows = db.query(SignalScore).filter_by(symbol="ICICIBANK").all()
        assert len(rows) == 5, f"expected 5 rows after idempotent run, got {len(rows)}"
        db.close()

    def test_returns_zero_when_no_feature_data(self, mem_db):
        """write_technical_scores() must return 0 gracefully when factor scores unavailable."""
        from services.signals.signal_writer import write_technical_scores

        _, Session = mem_db
        db = Session()

        with patch("services.signals.signal_writer.compute_factor_scores", return_value=None):
            count = write_technical_scores("UNKNOWN_SYM", db=db)

        assert count == 0
        db.close()


class TestGetLatestScores:
    def test_returns_both_classes(self, mem_db):
        """get_latest_scores() groups rows by dimension_class."""
        from services.signals.signal_writer import write_technical_scores, get_latest_scores

        _, Session = mem_db
        db = Session()

        fake_scores = _make_factor_scores("ZOMATO", "2026-06-05")
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=fake_scores):
            write_technical_scores("ZOMATO", db=db)

        result = get_latest_scores("ZOMATO", db=db)
        assert "technical" in result
        assert len(result["technical"]) == 5
        db.close()

    def test_returns_empty_for_unknown_symbol(self, mem_db):
        """get_latest_scores() returns empty dict when symbol has no rows."""
        from services.signals.signal_writer import get_latest_scores

        _, Session = mem_db
        db = Session()

        result = get_latest_scores("NOTEXIST", db=db)
        assert result == {}
        db.close()

    def test_each_entry_has_required_keys(self, mem_db):
        """Each dimension entry returned by get_latest_scores() has score, label, description, source_feature."""
        from services.signals.signal_writer import write_technical_scores, get_latest_scores

        _, Session = mem_db
        db = Session()

        fake_scores = _make_factor_scores("RELIANCE", "2026-06-05")
        with patch("services.signals.signal_writer.compute_factor_scores", return_value=fake_scores):
            write_technical_scores("RELIANCE", db=db)

        result = get_latest_scores("RELIANCE", db=db)
        for entry in result.get("technical", []):
            assert "dimension" in entry
            assert "score" in entry
            assert "label" in entry
            assert "description" in entry
            assert "source_feature" in entry
            assert "as_of" in entry
        db.close()
