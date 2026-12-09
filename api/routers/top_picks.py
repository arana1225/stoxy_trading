# api/routers/top_picks.py

from datetime import datetime, date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from core.config import load_stocks_config
from services.single_trade.top_picks import get_top_picks  # Service layer logic
from storage.db import fetchall

router = APIRouter(prefix="/top-picks", tags=["Top Picks"])


def generate_summary(picks: List[Dict[str, Any]]) -> str:
    """
    Generates a simple AI-style summary for Top Picks.
    Non-intrusive, safe, no dependency.
    """

    if not picks:
        return "No strong trading opportunities found today. Market may be uncertain or low confidence."

    top = picks[0]

    symbol = top.get("symbol")
    ret = float(top.get("return_pct", 0))
    conf = float(top.get("confidence_pct", 0))
    regime = top.get("regime", "NORMAL")

    tone = "strong" if conf > 70 else "moderate" if conf > 60 else "cautious"

    return (
        f"Top opportunity today is {symbol} with an expected return of "
        f"{ret:.1f}% and confidence of {conf:.0f}%. "
        f"Overall market signals appear {tone.lower()} under {regime.lower()} conditions."
    )

# -------------------------------------------------------------------------
# DIAGNOSIS HELPERS (READ-ONLY, SAFE)
# -------------------------------------------------------------------------


def load_horizon_diagnosis_map() -> Dict[int, str]:
    """
    Returns a mapping:
        { horizon_days (int) : state ('HEALTHY' | 'WARNING' | 'CRITICAL') }

    Missing horizon defaults to CRITICAL (safe-by-default).
    """
    today = date.today()
    rows = fetchall(
        """
        SELECT horizon_days, state
        FROM model_diagnosis_daily
        WHERE diagnosis_date = ?
        """,
        (today,),
    )
    return {int(h): state for h, state in rows}


def apply_diagnosis_gating(
    picks: List[Dict[str, Any]],
    diagnosis_map: Dict[int, str],
) -> List[Dict[str, Any]]:
    """
    Applies horizon-level diagnosis rules:
      - CRITICAL → drop pick
      - WARNING  → dampen confidence
      - HEALTHY  → unchanged

    Does NOT change ranking logic, only filters/dampens.
    """
    gated: List[Dict[str, Any]] = []

    for p in picks:
        horizon = int(p.get("horizon_days", 0))
        state = diagnosis_map.get(horizon, "CRITICAL")

        # 🚫 Drop completely if horizon is CRITICAL
        if state == "CRITICAL":
            continue

        confidence = float(p.get("confidence_pct", 0.0))

        # ❄️ Dampening for WARNING
        if state == "WARNING":
            confidence *= 0.8

        # Add non-breaking fields
        p["diagnosis_state"] = state
        p["effective_confidence"] = confidence

        gated.append(p)

    return gated


# -------------------------------------------------------------------------
# MAIN ENDPOINT — SHOWN ON HOMESCREEN
# -------------------------------------------------------------------------
@router.get("/")
def fetch_top_picks(
    user_type: str = Query(
        "free",
        description="User type: 'free' or 'pro'. Determines result limit.",
    ),
    profile: str = Query(
        "balanced",
        description="Risk profile: 'conservative' | 'balanced' | 'aggressive'",
    ),
    limit: Optional[int] = Query(
        None,
        description="Optional explicit limit. Will never exceed free/pro cap.",
        ge=1,
        le=50,
    ),
) -> Dict[str, Any]:
    """
    🚀 Return HOMESCREEN TOP PICKS (our best recommendations).

    - FREE users → max 5 picks
    - PRO users  → max 20 picks

    These picks are “confidence-first” — stocks that:
      ✓ have strongest confidence
      ✓ have best expected positive return
      ✓ pass model health checks (diagnosis)
    """

    if user_type not in ("free", "pro"):
        raise HTTPException(
            status_code=400,
            detail="user_type must be 'free' or 'pro'",
        )

    cfg = load_stocks_config()
    tp_cfg = cfg.get("top_picks", {}) or {}

    max_free = int(tp_cfg.get("max_free", 5))
    max_pro = int(tp_cfg.get("max_pro", 20))

    # Hard caps
    hard_cap = max_free if user_type == "free" else max_pro

    # Apply explicit limit but enforce the cap
    if limit is None or limit > hard_cap:
        limit = hard_cap

    # -----------------------------
    # Fetch ranked picks (existing logic)
    # -----------------------------
    picks: List[Dict[str, Any]] = get_top_picks(
        user_type=user_type,
        profile=profile,
        limit=limit,
    )

    # -----------------------------
    # Apply diagnosis gating (NEW)
    # -----------------------------
    diagnosis_map = load_horizon_diagnosis_map()
    picks = apply_diagnosis_gating(picks, diagnosis_map)

    return {
        "as_of": datetime.utcnow().isoformat(),
        "user_type": user_type,
        "profile": profile,
        "limit": limit,
        "count": len(picks),
        "summary": generate_summary(picks),
        "picks": picks,
    }


# -------------------------------------------------------------------------
# INTERNAL / ADMIN: FORCE RECOMPUTE TOP PICKS
# -------------------------------------------------------------------------
@router.get("/refresh")
def refresh_top_picks_preview(
    user_type: str = Query(
        "free",
        description="User type: 'free' or 'pro'.",
    ),
    profile: str = Query(
        "balanced",
        description="Risk profile: 'conservative' | 'balanced' | 'aggressive'",
    ),
    limit: Optional[int] = Query(
        None,
        description="Optional explicit limit (never exceeds cap).",
        ge=1,
        le=50,
    ),
) -> Dict[str, Any]:
    """
    🔄 Force-refresh Top Picks — internal/admin use ONLY.
    Useful when your dashboard or cron job wants latest picks without caching.
    """

    if user_type not in ("free", "pro"):
        raise HTTPException(
            status_code=400,
            detail="user_type must be 'free' or 'pro'",
        )

    cfg = load_stocks_config()
    tp_cfg = cfg.get("top_picks", {}) or {}

    max_free = int(tp_cfg.get("max_free", 5))
    max_pro = int(tp_cfg.get("max_pro", 20))

    hard_cap = max_free if user_type == "free" else max_pro

    if limit is None or limit > hard_cap:
        limit = hard_cap

    # -----------------------------
    # Fetch ranked picks (existing logic)
    # -----------------------------
    picks: List[Dict[str, Any]] = get_top_picks(
        user_type=user_type,
        profile=profile,
        limit=limit,
        force_refresh=True,
    )

    # -----------------------------
    # Apply diagnosis gating (NEW)
    # -----------------------------
    diagnosis_map = load_horizon_diagnosis_map()
    picks = apply_diagnosis_gating(picks, diagnosis_map)

    return {
        "as_of": datetime.utcnow().isoformat(),
        "user_type": user_type,
        "profile": profile,
        "limit": limit,
        "count": len(picks),
        "picks": picks,
        "summary": generate_summary(picks),
        "refreshed": True,
    }
