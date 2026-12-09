"""
P1.7 — Mirror API router.

GET  /mirror/{user_id}          — full report (Pro) or teaser (Free)
POST /mirror/{user_id}/refresh  — force-recompute; returns fresh report

Tier handling:
  ?tier=free  → teaser: headline bleed number + section list + top bleed item
  ?tier=pro   → full Mirror payload (default)

Cache: computed results are cached 24 h in mirror_reports; /refresh bypasses.
Gate:  < 20 trades → 200 with status="insufficient_data" (not a 4xx error).
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from services.mirror import generate_mirror

router = APIRouter(prefix="/mirror", tags=["mirror"])


# ---------------------------------------------------------------------------
# GET /mirror/{user_id}
# ---------------------------------------------------------------------------

@router.get("/{user_id}")
def get_mirror(
    user_id: str,
    fy: str | None = Query(
        None,
        description="Indian FY label e.g. FY2025; omit for lifetime",
        pattern=r"^FY\d{4}$",
    ),
    tier: str = Query(
        "pro",
        description="User subscription tier: free | pro",
        pattern=r"^(free|pro)$",
    ),
):
    """
    Return the Mirror report for user_id.

    For Free tier: headline bleed number + section titles + upgrade CTA.
    For Pro tier: full attribution, behavioral, edge-finder, bleed, and narrative.
    """
    result = generate_mirror(user_id, fy)

    if result.get("status") == "insufficient_data":
        return result

    if tier == "free":
        return _build_teaser(result)

    return result


# ---------------------------------------------------------------------------
# POST /mirror/{user_id}/refresh
# ---------------------------------------------------------------------------

@router.post("/{user_id}/refresh")
def refresh_mirror(
    user_id: str,
    fy: str | None = Query(
        None,
        description="Indian FY label e.g. FY2025; omit for lifetime",
        pattern=r"^FY\d{4}$",
    ),
):
    """Force-recompute the Mirror report, bypassing the 24-hour cache."""
    result = generate_mirror(user_id, fy, force=True)
    return result


# ---------------------------------------------------------------------------
# Teaser builder (Free tier)
# ---------------------------------------------------------------------------

def _build_teaser(full: dict) -> dict:
    bleed = full.get("bleed", {})
    total_drag = bleed.get("total_estimated_drag_bps", 0.0)
    items = bleed.get("bleed_items", [])
    top_item = items[0] if items else None

    return {
        "status": "teaser",
        "user_id": full.get("user_id"),
        "fy": full.get("fy"),
        "generated_at": full.get("generated_at"),
        "total_estimated_drag_bps": total_drag,
        "top_bleed_item": top_item,
        "sections_available": [
            "attribution",
            "behavioral",
            "edge_finder",
            "bleed_report",
            "narrative",
        ],
        "upgrade_cta": (
            "Upgrade to Pro to see your full Skill & Bleed Audit: "
            "return attribution, behavioral fingerprint, hidden edge analysis, "
            "and your personalised Socratic narrative."
        ),
    }
