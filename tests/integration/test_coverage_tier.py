"""Phase 1 §7.1 — coverage tier assignment tests (RED phase).

The coverage tier engine evaluates per-symbol signal completeness and doc
coverage, then assigns one of three tiers:

  signal-grade — complete 5-dim core signals + recent docs (quarterly + news)
  doc-grade    — has recent docs but signals incomplete
  thin         — neither condition met

Spec ref: §3.11, §7.1 "Universe & doc coverage (tier assignment)" gate.

Tests run on SQLite using real ORM. Each test cleans up in teardown.
"""
import datetime as dt
import uuid

import pytest

from services.db.session import SessionLocal
from services.db.models import SignalScore, DocChunk

_TODAY = "2026-06-06"
_SYMBOL = "RELIANCE"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_CORE_DIMS = ("momentum", "valuation", "quality", "sentiment", "insider")
_HORIZONS = ("1d", "5d", "21d", "63d")


def _insert_complete_core_signals(symbol: str, as_of: str = _TODAY):
    """Insert a full 5×4 grid of core signal rows for a symbol."""
    db = SessionLocal()
    try:
        for dim in _CORE_DIMS:
            for h in _HORIZONS:
                row = SignalScore(
                    symbol=symbol.upper(),
                    as_of=as_of,
                    dimension=dim,
                    horizon=h,
                    dimension_class="core",
                    score=5,
                    confidence=None,
                    label=dim.capitalize(),
                    description=f"{dim} @ {h}",
                    source_feature=f"feat_{dim}",
                    source_url=None,
                    computed_method="test",
                    computed_at=dt.datetime.utcnow(),
                )
                db.merge(row)
        db.commit()
    finally:
        db.close()


def _insert_partial_core_signals(symbol: str, as_of: str = _TODAY, dims=("momentum",)):
    """Insert only a subset of core dimensions."""
    db = SessionLocal()
    try:
        for dim in dims:
            for h in _HORIZONS:
                row = SignalScore(
                    symbol=symbol.upper(),
                    as_of=as_of,
                    dimension=dim,
                    horizon=h,
                    dimension_class="core",
                    score=5,
                    confidence=None,
                    label=dim.capitalize(),
                    description=f"{dim} @ {h}",
                    source_feature=f"feat_{dim}",
                    source_url=None,
                    computed_method="test",
                    computed_at=dt.datetime.utcnow(),
                )
                db.merge(row)
        db.commit()
    finally:
        db.close()


def _insert_recent_docs(symbol: str, doc_type: str = "filing"):
    """Insert a recent doc chunk (within 90 days)."""
    db = SessionLocal()
    try:
        chunk = DocChunk(
            id=uuid.uuid4(),
            doc_id=uuid.uuid4(),
            ticker=symbol.upper(),
            doc_type=doc_type,
            source_id=f"test_{symbol}_{doc_type}",
            source_url=None,
            published_at=dt.datetime.utcnow() - dt.timedelta(days=10),
            retrieved_at=dt.datetime.utcnow(),
            chunk_index=0,
            title=f"{symbol} {doc_type}",
            chunk_text=f"Test content for {symbol} {doc_type}",
            event_type=None,
            safety_class=None,
            sectors=None,
            metadata_=None,
            embedding=None,
            object_storage_path=None,
        )
        db.add(chunk)
        db.commit()
    finally:
        db.close()


def _cleanup(symbol: str):
    db = SessionLocal()
    try:
        db.query(SignalScore).filter(SignalScore.symbol == symbol.upper()).delete()
        db.query(DocChunk).filter(DocChunk.ticker == symbol.upper()).delete()
        db.commit()
    finally:
        db.close()


def _cleanup_coverage(symbol: str):
    """Delete coverage tier rows for the test symbol."""
    from services.db.models import SymbolCoverage
    db = SessionLocal()
    try:
        db.query(SymbolCoverage).filter(SymbolCoverage.symbol == symbol.upper()).delete()
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Tests for compute_symbol_tier
# ---------------------------------------------------------------------------

class TestComputeSymbolTier:
    """Unit tests for the pure tier computation function."""

    def setup_method(self):
        _cleanup(_SYMBOL)

    def teardown_method(self):
        _cleanup(_SYMBOL)

    def test_signal_grade_when_complete_signals_and_recent_docs(self):
        from services.signals.coverage_tier import compute_symbol_tier
        _insert_complete_core_signals(_SYMBOL)
        _insert_recent_docs(_SYMBOL, "filing")
        _insert_recent_docs(_SYMBOL, "news")

        tier = compute_symbol_tier(_SYMBOL)
        assert tier == "signal-grade", f"Expected signal-grade, got {tier}"

    def test_doc_grade_when_only_docs_no_signals(self):
        from services.signals.coverage_tier import compute_symbol_tier
        _insert_recent_docs(_SYMBOL, "filing")
        _insert_recent_docs(_SYMBOL, "news")

        tier = compute_symbol_tier(_SYMBOL)
        assert tier == "doc-grade", f"Expected doc-grade, got {tier}"

    def test_doc_grade_when_signals_incomplete_but_docs_present(self):
        from services.signals.coverage_tier import compute_symbol_tier
        _insert_partial_core_signals(_SYMBOL, dims=("momentum", "valuation"))  # only 2/5
        _insert_recent_docs(_SYMBOL, "filing")

        tier = compute_symbol_tier(_SYMBOL)
        assert tier == "doc-grade", f"Expected doc-grade, got {tier}"

    def test_thin_when_no_signals_no_docs(self):
        from services.signals.coverage_tier import compute_symbol_tier
        tier = compute_symbol_tier(_SYMBOL)
        assert tier == "thin", f"Expected thin, got {tier}"

    def test_thin_when_signals_incomplete_and_no_docs(self):
        from services.signals.coverage_tier import compute_symbol_tier
        _insert_partial_core_signals(_SYMBOL, dims=("momentum",))

        tier = compute_symbol_tier(_SYMBOL)
        assert tier == "thin", f"Expected thin, got {tier}"

    def test_thin_when_only_stale_docs(self):
        """Docs older than 90 days should not count toward doc coverage."""
        from services.signals.coverage_tier import compute_symbol_tier
        db = SessionLocal()
        try:
            # Insert an old doc (120 days ago)
            chunk = DocChunk(
                id=uuid.uuid4(),
                doc_id=uuid.uuid4(),
                ticker=_SYMBOL.upper(),
                doc_type="filing",
                source_id="old_doc",
                source_url=None,
                published_at=dt.datetime.utcnow() - dt.timedelta(days=120),
                retrieved_at=dt.datetime.utcnow(),
                chunk_index=0,
                title="Old filing",
                chunk_text="Old content",
                event_type=None,
                safety_class=None,
                sectors=None,
                metadata_=None,
                embedding=None,
                object_storage_path=None,
            )
            db.add(chunk)
            db.commit()
        finally:
            db.close()

        tier = compute_symbol_tier(_SYMBOL)
        assert tier == "thin", f"Expected thin for stale docs, got {tier}"

    def test_returns_string_tier_value(self):
        """Return type must be a plain string, not an enum or None."""
        from services.signals.coverage_tier import compute_symbol_tier
        tier = compute_symbol_tier(_SYMBOL)
        assert isinstance(tier, str)
        assert tier in ("signal-grade", "doc-grade", "thin")


# ---------------------------------------------------------------------------
# Tests for write_coverage_tier (upsert to symbol_coverage table)
# ---------------------------------------------------------------------------

class TestWriteCoverageTier:
    """Integration tests for the DB upsert function."""

    def setup_method(self):
        _cleanup(_SYMBOL)
        _cleanup_coverage(_SYMBOL)

    def teardown_method(self):
        _cleanup(_SYMBOL)
        _cleanup_coverage(_SYMBOL)

    def test_writes_tier_row_to_db(self):
        from services.signals.coverage_tier import write_coverage_tier
        from services.db.models import SymbolCoverage

        write_coverage_tier(_SYMBOL, "thin")

        db = SessionLocal()
        try:
            row = db.query(SymbolCoverage).filter(SymbolCoverage.symbol == _SYMBOL).one_or_none()
            assert row is not None
            assert row.tier == "thin"
            assert row.evaluated_at is not None
        finally:
            db.close()

    def test_idempotent_upsert(self):
        """Writing the same tier twice must not create duplicate rows."""
        from services.signals.coverage_tier import write_coverage_tier
        from services.db.models import SymbolCoverage

        write_coverage_tier(_SYMBOL, "thin")
        write_coverage_tier(_SYMBOL, "signal-grade")  # updated

        db = SessionLocal()
        try:
            rows = db.query(SymbolCoverage).filter(SymbolCoverage.symbol == _SYMBOL).all()
            assert len(rows) == 1
            assert rows[0].tier == "signal-grade"
        finally:
            db.close()

    def test_evaluated_at_is_set(self):
        from services.signals.coverage_tier import write_coverage_tier
        from services.db.models import SymbolCoverage

        before = dt.datetime.utcnow()
        write_coverage_tier(_SYMBOL, "doc-grade")
        after = dt.datetime.utcnow()

        db = SessionLocal()
        try:
            row = db.query(SymbolCoverage).filter(SymbolCoverage.symbol == _SYMBOL).one()
            assert before <= row.evaluated_at <= after
        finally:
            db.close()


# ---------------------------------------------------------------------------
# Tests for assign_coverage_tiers (batch across universe)
# ---------------------------------------------------------------------------

class TestAssignCoverageTiers:
    """Tests for the batch assignment function used by the pipeline."""

    _SYMBOLS = ["RELIANCE", "TCS"]

    def setup_method(self):
        for s in self._SYMBOLS:
            _cleanup(s)
            _cleanup_coverage(s)

    def teardown_method(self):
        for s in self._SYMBOLS:
            _cleanup(s)
            _cleanup_coverage(s)

    def test_every_symbol_gets_a_tier(self):
        """§7.1 gate: 0 stocks silently in no tier."""
        from services.signals.coverage_tier import assign_coverage_tiers
        from services.db.models import SymbolCoverage

        assign_coverage_tiers(self._SYMBOLS)

        db = SessionLocal()
        try:
            rows = db.query(SymbolCoverage).filter(
                SymbolCoverage.symbol.in_(self._SYMBOLS)
            ).all()
            covered = {r.symbol for r in rows}
            for sym in self._SYMBOLS:
                assert sym in covered, f"{sym} has no coverage tier — §7.1 gate violation"
        finally:
            db.close()

    def test_returns_summary_dict(self):
        from services.signals.coverage_tier import assign_coverage_tiers
        result = assign_coverage_tiers(self._SYMBOLS)
        assert "total" in result
        assert "signal_grade" in result
        assert "doc_grade" in result
        assert "thin" in result
        assert result["total"] == len(self._SYMBOLS)
        assert result["signal_grade"] + result["doc_grade"] + result["thin"] == result["total"]

    def test_signal_grade_symbol_counted_correctly(self):
        from services.signals.coverage_tier import assign_coverage_tiers

        _insert_complete_core_signals("RELIANCE")
        _insert_recent_docs("RELIANCE", "filing")
        _insert_recent_docs("RELIANCE", "news")

        result = assign_coverage_tiers(self._SYMBOLS)
        assert result["signal_grade"] >= 1

    def test_thin_symbol_flagged_in_summary(self):
        """TCS with no data must show up in the thin count."""
        from services.signals.coverage_tier import assign_coverage_tiers

        result = assign_coverage_tiers(self._SYMBOLS)
        assert result["thin"] >= 1
