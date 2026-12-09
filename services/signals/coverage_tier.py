"""Phase 1 §3.11/§7.1 — coverage tier assignment.

Evaluates per-symbol signal completeness and doc coverage, assigns one of:

  signal-grade — complete 5-dim core signals AND recent docs within DOC_WINDOW_DAYS
  doc-grade    — has recent docs but <5 core signal dimensions present
  thin         — neither condition met; chat degrades gracefully per §3.10

The compliance gate reads symbol_coverage at serve time.  A missing row is
treated as 'thin'.  This module is invoked by the signal ingestion pipeline
after signal writing completes.

Spec: §3.11, §7.1 "Universe & doc coverage (tier assignment)" gate.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Optional

logger = logging.getLogger("stoxy.signals.coverage_tier")

# All five core dimensions that must be present for signal-grade status.
_CORE_DIMS = frozenset(("momentum", "valuation", "quality", "sentiment", "insider"))
_REQUIRED_DIM_COUNT = len(_CORE_DIMS)  # 5

# A doc is "recent" if its published_at is within this window.
DOC_WINDOW_DAYS = 90


# ---------------------------------------------------------------------------
# Tier computation — pure function, no side effects
# ---------------------------------------------------------------------------

def compute_symbol_tier(symbol: str) -> str:
    """Return the coverage tier string for the given symbol.

    Reads signal_scores + doc_chunks from the DB.  Returns one of:
      "signal-grade" | "doc-grade" | "thin"
    """
    from services.db.session import SessionLocal
    from services.db.models import SignalScore, DocChunk

    sym = symbol.upper()
    cutoff = dt.datetime.utcnow() - dt.timedelta(days=DOC_WINDOW_DAYS)

    db = SessionLocal()
    try:
        # 1. Count distinct core dimensions with any as_of present.
        rows = (
            db.query(SignalScore.dimension)
            .filter(
                SignalScore.symbol == sym,
                SignalScore.dimension_class == "core",
            )
            .distinct()
            .all()
        )
        dims_present = {r[0] for r in rows} & _CORE_DIMS
        signal_complete = len(dims_present) >= _REQUIRED_DIM_COUNT

        # 2. Check for any recent filing.
        has_recent_filing = (
            db.query(DocChunk.id)
            .filter(
                DocChunk.ticker == sym,
                DocChunk.doc_type == "filing",
                DocChunk.published_at >= cutoff,
            )
            .first()
        ) is not None

        # 3. Check for any recent news article.
        has_recent_news = (
            db.query(DocChunk.id)
            .filter(
                DocChunk.ticker == sym,
                DocChunk.doc_type == "news",
                DocChunk.published_at >= cutoff,
            )
            .first()
        ) is not None

        has_recent_doc = has_recent_filing or has_recent_news

        if signal_complete and has_recent_doc:
            return "signal-grade"
        if has_recent_doc:
            return "doc-grade"
        return "thin"

    finally:
        db.close()


# ---------------------------------------------------------------------------
# DB upsert — writes the computed tier into symbol_coverage
# ---------------------------------------------------------------------------

def write_coverage_tier(symbol: str, tier: str) -> None:
    """Upsert a coverage tier row for the given symbol.

    This is a pure upsert — calling it twice with different tiers overwrites
    the first write (last-write-wins, idempotent by symbol PK).
    """
    from services.db.session import SessionLocal
    from services.db.models import SymbolCoverage

    sym = symbol.upper()
    now = dt.datetime.utcnow()

    db = SessionLocal()
    try:
        existing = (
            db.query(SymbolCoverage)
            .filter(SymbolCoverage.symbol == sym)
            .one_or_none()
        )
        if existing is None:
            existing = SymbolCoverage(symbol=sym)
            db.add(existing)

        existing.tier = tier
        existing.evaluated_at = now
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Batch assignment — called by the pipeline for the full universe
# ---------------------------------------------------------------------------

def assign_coverage_tiers(
    symbols: list[str],
) -> dict:
    """Compute and store coverage tiers for every symbol in the list.

    Returns a summary dict:
      {total, signal_grade, doc_grade, thin}

    §7.1 gate: every symbol in the input list must receive a tier — 0 stocks
    silently skipped.
    """
    summary = {"total": len(symbols), "signal_grade": 0, "doc_grade": 0, "thin": 0}

    for sym in symbols:
        try:
            tier = compute_symbol_tier(sym)
            write_coverage_tier(sym, tier)

            if tier == "signal-grade":
                summary["signal_grade"] += 1
            elif tier == "doc-grade":
                summary["doc_grade"] += 1
            else:
                summary["thin"] += 1

            logger.debug("coverage_tier: %s → %s", sym, tier)
        except Exception as exc:
            # Even on error, assign 'thin' so no symbol is silently untiered.
            logger.error("coverage_tier: %s — error, defaulting to thin: %s", sym, exc)
            try:
                write_coverage_tier(sym, "thin")
            except Exception:
                pass
            summary["thin"] += 1

    logger.info(
        "coverage_tier: DONE — total=%d signal_grade=%d doc_grade=%d thin=%d",
        summary["total"], summary["signal_grade"], summary["doc_grade"], summary["thin"],
    )
    return summary
