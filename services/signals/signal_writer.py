"""
Phase 1 — Signal store writer.

Public API
----------
    write_technical_scores(symbol, *, db=None) -> int
        Compute the 5 technical factor dims for `symbol` via compute_factor_scores()
        and upsert them into signal_scores.  Returns the row count written (0 on miss).
        All rows get dimension_class='technical', horizon='21d' (the technical panel's
        primary window per Phase-0 spec).

    get_latest_scores(symbol, *, db=None) -> dict[str, list[dict]]
        Read the most-recent signal_scores rows for `symbol` and return them grouped
        by dimension_class.  Each entry is a plain dict suitable for JSON.

Both functions accept an optional SQLAlchemy Session via `db`.  When omitted they
open and close their own session so callers (scheduled jobs, CLI) don't need to
manage the session lifecycle.

Provenance contract (CLAUDE.md §Chat v2 Phase-0 §1.1, v1.7):
  Every row must carry source_feature, computed_method, and computed_at so the
  compliance gate can ground any score claim to a source + timestamp.
  horizon is part of the primary key: (symbol, as_of, dimension, horizon).
  Technical dims use horizon='21d' — the 21-day rolling window is their primary reading.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Optional

logger = logging.getLogger("stoxy.signals.signal_writer")

from services.signaling.factor_scores import compute_factor_scores  # noqa: E402

# Dimension metadata: maps factor_scores dim name → (source_feature, computed_method, source_url)
# source_url is None for technical dims (derived from local feature parquets, not an external URL).
_TECHNICAL_PROVENANCE: dict[str, tuple[str, str, Optional[str]]] = {
    "momentum":   ("return_21d",    "percentile_vs_universe", None),
    "trend":      ("price_vs_ma_10", "ratio_normalized",       None),
    "volatility": ("atr_14",         "inverted_percentile",    None),
    "liquidity":  ("volume_zscore",  "percentile_vs_universe", None),
    "coverage":   ("coverage_level", "tier_score",             None),
}

# Technical dims are derived from the 21-day rolling window.
_TECHNICAL_HORIZON = "21d"


def write_technical_scores(
    symbol: str,
    *,
    db=None,
) -> int:
    """Compute and upsert the 5 technical factor dims for `symbol`.

    Uses compute_factor_scores() from services.signaling.factor_scores.
    Returns the number of rows upserted (5 on success, 0 when data unavailable).
    Idempotent: re-running for the same (symbol, as_of, dimension, horizon) replaces
    existing rows.
    """
    from services.db.models import SignalScore

    scores = compute_factor_scores(symbol)
    if scores is None:
        logger.debug("write_technical_scores(%s): no factor data — skipping", symbol)
        return 0

    as_of = scores.as_of or dt.date.today().isoformat()
    computed_at = dt.datetime.utcnow().replace(microsecond=0)

    _own_session = db is None
    if _own_session:
        from services.db.session import SessionLocal
        db = SessionLocal()

    try:
        count = 0
        for factor in scores.factors:
            source_feature, computed_method, source_url = _TECHNICAL_PROVENANCE.get(
                factor.name, (factor.name, "factor_scores_v1", None)
            )
            pk = {
                "symbol": symbol.upper(),
                "as_of": as_of,
                "dimension": factor.name,
                "horizon": _TECHNICAL_HORIZON,
            }
            existing = db.get(SignalScore, pk)
            if existing is not None:
                existing.score = factor.score
                existing.label = factor.label
                existing.description = factor.description
                existing.source_feature = source_feature
                existing.source_url = source_url
                existing.computed_method = computed_method
                existing.computed_at = computed_at
            else:
                db.add(SignalScore(
                    symbol=symbol.upper(),
                    as_of=as_of,
                    dimension=factor.name,
                    horizon=_TECHNICAL_HORIZON,
                    dimension_class="technical",
                    score=factor.score,
                    confidence=None,
                    label=factor.label,
                    description=factor.description,
                    source_feature=source_feature,
                    source_url=source_url,
                    computed_method=computed_method,
                    computed_at=computed_at,
                ))
            count += 1

        db.commit()
        logger.info(
            "write_technical_scores(%s): upserted %d rows for as_of=%s horizon=%s",
            symbol, count, as_of, _TECHNICAL_HORIZON,
        )
        return count

    except Exception as exc:
        db.rollback()
        logger.warning("write_technical_scores(%s): failed: %s", symbol, exc)
        return 0
    finally:
        if _own_session:
            db.close()


def get_latest_scores(
    symbol: str,
    *,
    db=None,
) -> dict[str, list[dict]]:
    """Return the most-recent signal_scores rows for `symbol` grouped by dimension_class.

    Result shape:
        {
          "technical": [
            {"dimension": "momentum", "horizon": "21d", "score": 7, "label": "...",
             "description": "...", "source_feature": "return_21d",
             "as_of": "2026-06-05", "computed_at": "...", "confidence": null},
            ...
          ],
          "core": [...]   # populated once core dim writer is added
        }

    Returns {} when the symbol has no rows.
    """
    from services.db.models import SignalScore

    _own_session = db is None
    if _own_session:
        from services.db.session import SessionLocal
        db = SessionLocal()

    try:
        rows = (
            db.query(SignalScore)
            .filter(SignalScore.symbol == symbol.upper())
            .order_by(SignalScore.as_of.desc(), SignalScore.dimension, SignalScore.horizon)
            .all()
        )

        if not rows:
            return {}

        # Keep only the freshest as_of per (dimension, horizon) pair
        latest: dict[tuple[str, str], SignalScore] = {}
        for row in rows:
            key = (row.dimension, row.horizon)
            if key not in latest:
                latest[key] = row

        grouped: dict[str, list[dict]] = {}
        for row in latest.values():
            entry = {
                "dimension": row.dimension,
                "horizon": row.horizon,
                "score": row.score,
                "confidence": row.confidence,
                "label": row.label,
                "description": row.description,
                "source_feature": row.source_feature,
                "source_url": row.source_url,
                "computed_method": row.computed_method,
                "as_of": row.as_of,
                "computed_at": row.computed_at.isoformat() if row.computed_at else None,
            }
            grouped.setdefault(row.dimension_class, []).append(entry)

        return grouped

    except Exception as exc:
        logger.warning("get_latest_scores(%s): failed: %s", symbol, exc)
        return {}
    finally:
        if _own_session:
            db.close()
