"""Phase 1 — SignalScore ORM model unit tests.

Tests verify the schema contract pinned in CLAUDE.md §Chat v2 Phase-0 data contracts
(updated to v1.7: horizon added to PK):
  PK: (symbol, as_of, dimension, horizon)
  as_of stored as "YYYY-MM-DD" string (cross-dialect portability)
  horizon: "1d" | "5d" | "21d" | "63d"
  Columns: dimension_class, score (0–10 int), confidence (nullable), label, description,
           source_feature, source_url (nullable), computed_method, computed_at
"""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from services.db.session import Base

_AS_OF = "2026-06-05"


@pytest.fixture()
def mem_session():
    """In-memory SQLite session with all tables created."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    yield db
    db.close()
    engine.dispose()


def test_signal_score_table_exists(mem_session):
    """signal_scores table must be present after create_all."""
    result = mem_session.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' AND name='signal_scores'")
    ).fetchone()
    assert result is not None, "signal_scores table not created"


def test_signal_score_insert_and_read(mem_session):
    """Insert a core-dimension row and read it back with correct field values."""
    from services.db.models import SignalScore

    row = SignalScore(
        symbol="RELIANCE",
        as_of=_AS_OF,
        dimension="momentum",
        horizon="21d",
        dimension_class="core",
        score=7,
        label="Momentum",
        description="1-month return ranks at the 70th percentile",
        source_feature="return_21d",
        computed_method="percentile_vs_universe",
        computed_at=dt.datetime(2026, 6, 6, 10, 0, 0),
    )
    mem_session.add(row)
    mem_session.commit()

    fetched = mem_session.get(
        SignalScore, {"symbol": "RELIANCE", "as_of": _AS_OF, "dimension": "momentum", "horizon": "21d"}
    )
    assert fetched is not None
    assert fetched.score == 7
    assert fetched.dimension_class == "core"
    assert fetched.source_feature == "return_21d"
    assert fetched.computed_method == "percentile_vs_universe"
    assert fetched.label == "Momentum"
    assert fetched.horizon == "21d"


def test_signal_score_composite_pk_prevents_duplicate(mem_session):
    """Inserting duplicate (symbol, as_of, dimension, horizon) must raise IntegrityError."""
    from sqlalchemy.exc import IntegrityError
    from services.db.models import SignalScore

    kwargs = dict(
        symbol="TCS",
        as_of=_AS_OF,
        dimension="valuation",
        horizon="5d",
        dimension_class="core",
        score=5,
        label="Valuation",
        description="P/E vs sector benchmark",
        source_feature="pe_ratio",
        computed_method="rule_set_vs_sector",
        computed_at=dt.datetime(2026, 6, 6, 10, 0, 0),
    )
    mem_session.add(SignalScore(**kwargs))
    mem_session.commit()

    mem_session.add(SignalScore(**kwargs))
    with pytest.raises(IntegrityError):
        mem_session.commit()


def test_signal_score_technical_dimension_class(mem_session):
    """Technical-class dimensions (trend, volatility, liquidity, coverage) must be storable."""
    from services.db.models import SignalScore

    row = SignalScore(
        symbol="HDFCBANK",
        as_of=_AS_OF,
        dimension="trend",
        horizon="21d",
        dimension_class="technical",
        score=6,
        label="Trend",
        description="Price 3.2% above 10-day moving average",
        source_feature="price_vs_ma_10",
        computed_method="ratio_normalized",
        computed_at=dt.datetime(2026, 6, 6, 10, 0, 0),
    )
    mem_session.add(row)
    mem_session.commit()

    fetched = mem_session.get(
        SignalScore, {"symbol": "HDFCBANK", "as_of": _AS_OF, "dimension": "trend", "horizon": "21d"}
    )
    assert fetched is not None
    assert fetched.dimension_class == "technical"


def test_signal_score_score_range(mem_session):
    """score must accept boundary values 0, 5, and 10 across different horizons."""
    from services.db.models import SignalScore

    for score_val, dim, horizon in [(0, "insider", "1d"), (5, "quality", "5d"), (10, "sentiment", "21d")]:
        row = SignalScore(
            symbol="ZOMATO",
            as_of=_AS_OF,
            dimension=dim,
            horizon=horizon,
            dimension_class="core",
            score=score_val,
            label=dim.title(),
            description="test",
            source_feature="test_feature",
            computed_method="test_method",
            computed_at=dt.datetime(2026, 6, 6, 10, 0, 0),
        )
        mem_session.add(row)
    mem_session.commit()

    rows = mem_session.query(SignalScore).filter_by(symbol="ZOMATO").all()
    assert len(rows) == 3
    scores = {r.dimension: r.score for r in rows}
    assert scores["insider"] == 0
    assert scores["quality"] == 5
    assert scores["sentiment"] == 10
