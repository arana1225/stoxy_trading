"""
/sectors API endpoints.

Provides sector-level analytics derived from:
  - NIFTY sectoral index OHLCV (fetch_sector_indices)
  - Sector-relative feature columns in per-symbol feature parquets
    (build_sector_features)

Route order matters: /sectors/rotation/current must be declared before
/sectors/{sector_name} so FastAPI doesn't match "rotation" as a sector name.
"""

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query

from services.sectors.sector_service import (
    get_all_sectors_summary,
    get_rotation_snapshot,
    get_sector_detail,
    get_sector_movers,
)

router = APIRouter(prefix="/sectors", tags=["sectors"])


@router.get("/rotation/current")
def sectors_rotation_current():
    """
    Ranked sector rotation snapshot across all sectors.
    BUY = top-3 by 3-month return, AVOID = bottom-3, HOLD = middle.
    Each entry includes `data_source` (sector_index | equal_weight_constituents).
    """
    try:
        return get_rotation_snapshot()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("")
def sectors_list():
    """
    Summary for all sectors: index stats, breadth, dispersion, regime.
    Fields are null when sector index parquets have not been fetched yet.
    """
    try:
        return get_all_sectors_summary()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{sector_name}/movers")
def sector_movers(
    sector_name: str,
    window: Literal["1d", "1w", "1m"] = Query(default="1d"),
):
    """
    Top and bottom 5 movers within a sector for the given return window.
    window: 1d (today), 1w (5 trading days), 1m (21 trading days).
    """
    try:
        result = get_sector_movers(sector_name, window)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail=f"Sector '{sector_name}' not found")
    return result


@router.get("/{sector_name}")
def sector_detail(sector_name: str):
    """
    Full detail for one sector: index stats, symbol rankings (by sector_rank_3m),
    top/bottom movers today, breadth, dispersion, regime.
    """
    try:
        result = get_sector_detail(sector_name)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail=f"Sector '{sector_name}' not found")
    return result
