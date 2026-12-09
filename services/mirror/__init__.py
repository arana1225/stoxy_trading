"""
services/mirror/__init__.py
P1.7 — Mirror orchestrator.

Orchestrates:
  1. Return attribution (P1.4) — Brinson decomposition + XIRR
  2. Behavioral classifier (P1.5) — 7 patterns + archetype
  3. Hidden edge finder (P1.6) — segment expectancy with BH FDR
  4. Bleed report (P1.7) — ranked drag items
  5. LLM narrative (P1.7) — Socratic audit text
  6. Persist + cache in mirror_reports (24 h TTL)

Gate: requires >= 20 trades.

Public interface:
  generate_mirror(user_id, fy=None, *, force=False) -> dict
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger("stoxy.mirror")

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"
_CACHE_HOURS = 24
_MIN_TRADES = 20


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _db_conn() -> sqlite3.Connection:
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3  # type: ignore[import]
            conn = sqlcipher3.connect(str(_DB_PATH))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(_DB_PATH))
    except ImportError:
        conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.row_factory = sqlite3.Row
    return conn


def _load_cached(conn: sqlite3.Connection, user_id: str) -> Optional[dict]:
    cutoff = (datetime.utcnow() - timedelta(hours=_CACHE_HOURS)).isoformat()
    row = conn.execute(
        """
        SELECT attribution, bleed_items, total_bleed, edge_segments,
               narrative, trade_count_basis, generated_at
        FROM mirror_reports
        WHERE user_id = ? AND generated_at >= ?
        ORDER BY generated_at DESC LIMIT 1
        """,
        (user_id, cutoff),
    ).fetchone()
    return dict(row) if row else None


def _persist(
    conn: sqlite3.Connection,
    user_id: str,
    attr: dict,
    bleed: dict,
    edges: dict,
    clf: dict,
    narrative: str,
) -> None:
    # Store the full attribution + behavioral result together in the attribution column
    # so cache reconstruction has everything it needs.
    attr_with_clf = dict(attr)
    attr_with_clf["behavioral"] = {
        "archetype": clf.get("archetype") if clf.get("status") == "ok" else None,
        "patterns": clf.get("patterns", []) if clf.get("status") == "ok" else [],
        "status": clf.get("status"),
    }
    conn.execute(
        """
        INSERT INTO mirror_reports
            (user_id, attribution, bleed_items, total_bleed,
             edge_segments, narrative, trade_count_basis)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            json.dumps(attr_with_clf),
            json.dumps(bleed.get("bleed_items", [])),
            bleed.get("total_estimated_drag_bps", 0.0),
            json.dumps(edges),
            narrative,
            bleed.get("trade_count", 0),
        ),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Payload assembly
# ---------------------------------------------------------------------------

def _assemble_payload(
    user_id: str,
    attr: dict,
    clf: dict,
    bleed: dict,
    edges: dict,
    narrative: str,
    cached: bool = False,
) -> dict:
    return {
        "status": "ok",
        "user_id": user_id,
        "fy": attr.get("fy", "lifetime"),
        "generated_at": datetime.utcnow().isoformat(),
        "cached": cached,
        "attribution": {
            "portfolio_xirr": attr.get("portfolio_xirr"),
            "benchmark_return": attr.get("benchmark_return"),
            "benchmark_available": attr.get("benchmark_available"),
            "components": attr.get("components", {}),
            "by_symbol": attr.get("by_symbol", []),
            "corp_action_flags": attr.get("corp_action_flags", []),
            "data_quality_warnings": attr.get("data_quality_warnings", []),
        },
        "behavioral": {
            "archetype": clf.get("archetype") if clf.get("status") == "ok" else None,
            "patterns": clf.get("patterns", []) if clf.get("status") == "ok" else [],
            "status": clf.get("status"),
            "trade_count": clf.get("trade_count"),
        },
        "edges": {
            "significant_segments": edges.get("significant_segments", []),
            "all_segments": edges.get("all_segments", []),
            "dimensions_tested": edges.get("dimensions_tested", []),
            "closed_position_count": edges.get("closed_position_count"),
            "status": edges.get("status"),
        },
        "bleed": bleed,
        "narrative": narrative,
    }


def _assemble_from_cache(user_id: str, row: dict) -> dict:
    try:
        attr_with_clf: dict = json.loads(row.get("attribution") or "{}")
        bleed_items: list = json.loads(row.get("bleed_items") or "[]")
        edges: dict = json.loads(row.get("edge_segments") or "{}")
    except Exception:
        attr_with_clf, bleed_items, edges = {}, [], {}

    clf_block = attr_with_clf.pop("behavioral", {"archetype": None, "patterns": [], "status": "unknown"})
    total_drag = sum(i.get("estimated_annual_drag_bps", 0) for i in bleed_items)

    bleed = {
        "status": "ok",
        "user_id": user_id,
        "fy": attr_with_clf.get("fy", "lifetime"),
        "trade_count": row.get("trade_count_basis", 0),
        "bleed_items": bleed_items,
        "total_estimated_drag_bps": total_drag,
        "positive_edges": [
            s for s in edges.get("significant_segments", [])
            if s.get("direction") == "positive"
        ],
    }

    return {
        "status": "ok",
        "user_id": user_id,
        "fy": attr_with_clf.get("fy", "lifetime"),
        "generated_at": row.get("generated_at"),
        "cached": True,
        "attribution": {
            "portfolio_xirr": attr_with_clf.get("portfolio_xirr"),
            "benchmark_return": attr_with_clf.get("benchmark_return"),
            "benchmark_available": attr_with_clf.get("benchmark_available"),
            "components": attr_with_clf.get("components", {}),
            "by_symbol": attr_with_clf.get("by_symbol", []),
            "corp_action_flags": attr_with_clf.get("corp_action_flags", []),
            "data_quality_warnings": attr_with_clf.get("data_quality_warnings", []),
        },
        "behavioral": clf_block,
        "edges": {
            "significant_segments": edges.get("significant_segments", []),
            "all_segments": edges.get("all_segments", []),
            "dimensions_tested": edges.get("dimensions_tested", []),
            "closed_position_count": edges.get("closed_position_count"),
            "status": edges.get("status"),
        },
        "bleed": bleed,
        "narrative": row.get("narrative") or "",
    }


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_mirror(
    user_id: str,
    fy: Optional[str] = None,
    *,
    force: bool = False,
) -> dict:
    """
    Orchestrate the full Mirror report for user_id.

    Parameters
    ----------
    user_id : Supabase user UUID
    fy      : "FY2025" etc. or None for lifetime
    force   : bypass the 24-hour cache and recompute from scratch

    Returns
    -------
    Full Mirror payload dict, or a gated/error dict when data is insufficient.
    """
    from services.mirror.attribution import attribute
    from services.mirror.behavioral_clf import classify
    from services.mirror.edge_finder import find_edges
    from services.mirror.bleed_report import build_bleed_report
    from services.mirror.narrative import generate_narrative

    conn = _db_conn()
    try:
        if not force:
            cached = _load_cached(conn, user_id)
            if cached is not None:
                logger.info("mirror: serving cached report for %s", user_id)
                return _assemble_from_cache(user_id, cached)

        logger.info("mirror: computing fresh report for %s (fy=%s)", user_id, fy)

        attr = attribute(user_id, fy)
        clf = classify(user_id, fy)
        edges = find_edges(user_id, fy)

        trade_count = attr.get("trade_count", 0)
        if trade_count < _MIN_TRADES:
            return {
                "status": "insufficient_data",
                "user_id": user_id,
                "min_trades_required": _MIN_TRADES,
                "trade_count": trade_count,
                "message": (
                    f"Mirror unlocks at {_MIN_TRADES} trades. "
                    f"You have {trade_count}."
                ),
            }

        bleed = build_bleed_report(user_id, fy, attr=attr, clf=clf, edges=edges)
        narrative = generate_narrative(bleed, clf, edges)

        _persist(conn, user_id, attr, bleed, edges, clf, narrative)

        return _assemble_payload(user_id, attr, clf, bleed, edges, narrative)
    finally:
        conn.close()
