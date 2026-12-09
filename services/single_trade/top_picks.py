"""
Top Picks Engine (Production Grade)
-----------------------------------

✔ Reads from prediction_snapshot (DB)
✔ No model execution
✔ Deterministic signals
✔ Regime-aware filtering
✔ Risk-adjusted scoring
✔ Diversification applied
✔ Cache supported
"""

from __future__ import annotations

import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta, date

from storage.db import fetchall
from services.single_trade.top_picks_cache import (
    load_cache, is_cache_fresh, save_cache
)

logger = logging.getLogger("services.top_picks")


# --------------------------------------
# CONFIG
# --------------------------------------
DEFAULT_HORIZON_DAYS = 5
HORIZON_FALLBACK_ORDER = [5, 1, 21, 63]

MIN_RETURN_PCT = 2.0
MIN_CONFIDENCE_PCT = 55.0

FREE_LIMIT = 5
PRO_LIMIT = 20


# --------------------------------------
# SCORING FUNCTION
# --------------------------------------
def _score_signal(row: Dict[str, Any]) -> float:
    """
    Production scoring:
    - Confidence weighted more than return
    - Caps extreme returns
    """

    if row["predicted_direction"] != "UP":
        return float("-inf")

    ret = float(row["predicted_return_pct"] or 0.0)
    conf = float(row["confidence_pct"] or 0.0)

    # Hard filters
    if ret < MIN_RETURN_PCT:
        return float("-inf")

    if conf < MIN_CONFIDENCE_PCT:
        return float("-inf")

    # Normalize
    ret_score = min(ret / 10.0, 1.0)     # cap at 10%
    conf_score = conf / 100.0

    # Weighted score
    score = (0.6 * conf_score) + (0.4 * ret_score)

    return score


# --------------------------------------
# DATE UTILS
# --------------------------------------
def _compute_sell_by(prediction_date: str, horizon_days: int) -> str:
    base = datetime.fromisoformat(str(prediction_date)).date()
    return (base + timedelta(days=horizon_days)).isoformat()


# --------------------------------------
# HORIZON SELECTION
# --------------------------------------
def _choose_horizon(
    rows: List[Dict[str, Any]],
    preferred_days: int
) -> Optional[Dict[str, Any]]:

    horizon_map = {int(r["horizon_days"]): r for r in rows}

    ordered = HORIZON_FALLBACK_ORDER.copy()
    if preferred_days not in ordered:
        ordered.insert(0, preferred_days)

    for d in ordered:
        if d in horizon_map:
            return horizon_map[d]

    return None


# --------------------------------------
# DIVERSIFICATION (BASIC)
# --------------------------------------
def _apply_diversification(picks: List[Dict[str, Any]], limit: int):
    """
    Prevent concentration (basic version).
    Later replace with sector mapping.
    """

    final = []
    seen_groups = set()

    for p in picks:
        group = p["symbol"][:3]  # crude grouping

        if group in seen_groups:
            continue

        seen_groups.add(group)
        final.append(p)

        if len(final) >= limit:
            break

    return final


# --------------------------------------
# MAIN FUNCTION
# --------------------------------------
def get_top_picks(
    user_type: str = "free",
    profile: str = "balanced",
    limit: Optional[int] = None,
    preferred_horizon_days: int = DEFAULT_HORIZON_DAYS,
    force_refresh: bool = False,
) -> List[Dict[str, Any]]:

    # ----------------------------------
    # Cache check
    # ----------------------------------
    if not force_refresh:
        cache = load_cache()
        if cache and is_cache_fresh(cache):
            logger.info("[TopPicks] Using cached results")
            cached = cache.get("pro" if user_type == "pro" else "free", [])
            return cached[:limit] if limit else cached

    logger.info("[TopPicks] Fetching from DB")

    # ----------------------------------
    # Fetch latest predictions
    # ----------------------------------
    rows = fetchall("""
    SELECT
        symbol,
        prediction_date,
        horizon_days,
        base_price,
        expected_price,
        predicted_return_pct,
        predicted_direction,
        confidence_pct,
        prob_up,
        model_version,
        regime
    FROM prediction_snapshot
    WHERE prediction_date = (
        SELECT MAX(prediction_date)
        FROM prediction_snapshot
    )
    """)

    if not rows:
        logger.warning("[TopPicks] No predictions found")
        return []

    # ----------------------------------
    # Group by symbol
    # ----------------------------------
    by_symbol: Dict[str, List[Dict[str, Any]]] = {}

    for r in rows:
        record = {
            "symbol": r[0],
            "prediction_date": r[1],
            "horizon_days": r[2],
            "base_price": r[3],
            "expected_price": r[4],
            "predicted_return_pct": r[5],
            "predicted_direction": r[6],
            "confidence_pct": r[7],
            "prob_up": r[8],
            "model_version": r[9],
            "regime": r[10] if len(r) > 10 else "NORMAL",
        }

        by_symbol.setdefault(record["symbol"], []).append(record)

    picks: List[Dict[str, Any]] = []

    # ----------------------------------
    # Process each symbol
    # ----------------------------------
    for symbol, records in by_symbol.items():

        chosen = _choose_horizon(records, preferred_horizon_days)
        if not chosen:
            continue

        # ----------------------------------
        # Regime filter
        # ----------------------------------
        regime = chosen.get("regime", "NORMAL")

        if regime == "HIGH_VOL" and chosen["confidence_pct"] < 65:
            continue

        # ----------------------------------
        # No-trade filter
        # ----------------------------------
        if chosen["confidence_pct"] < MIN_CONFIDENCE_PCT:
            continue

        score = _score_signal(chosen)
        if score == float("-inf"):
            continue

        picks.append({
            "symbol": symbol,
            "horizon_days": chosen["horizon_days"],
            "current_price": chosen["base_price"],
            "expected_price": chosen["expected_price"],
            "direction": chosen["predicted_direction"],
            "return_pct": float(chosen["predicted_return_pct"]),
            "confidence_pct": float(chosen["confidence_pct"]),
            "prob_up": float(chosen["prob_up"]),
            "score": float(score),
            "sell_by": _compute_sell_by(
                chosen["prediction_date"],
                chosen["horizon_days"]
            ),
            "regime": regime,
            "model_version": chosen["model_version"],
        })

    # ----------------------------------
    # Sort
    # ----------------------------------
    picks.sort(key=lambda x: x["score"], reverse=True)

    # ----------------------------------
    # Apply limits
    # ----------------------------------
    cap = PRO_LIMIT if user_type == "pro" else FREE_LIMIT
    if limit is None or limit > cap:
        limit = cap

    # ----------------------------------
    # Diversification
    # ----------------------------------
    final_picks = _apply_diversification(picks, limit)

    # ----------------------------------
    # Cache save
    # ----------------------------------
    try:
        save_cache({
            "free": final_picks[:FREE_LIMIT],
            "pro": final_picks[:PRO_LIMIT],
            "generated_at": datetime.utcnow().isoformat()
        })
    except Exception as e:
        logger.warning(f"[TopPicks] Cache save failed: {e}")

    return final_picks
