from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from schemas.feedback import FeedbackIn, FeedbackOut
from services.auth.deps import UserClaims, get_current_user
from storage.feedback_store import FeedbackStore, get_store

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackOut)
def create_feedback(
    payload: FeedbackIn,
    store: FeedbackStore = Depends(get_store),
) -> FeedbackOut:
    try:
        fid = store.add_feedback(payload)
        fb = store.get_by_id(fid)
        if not fb:
            raise HTTPException(status_code=500, detail="Failed to persist feedback")
        return fb
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/all", response_model=List[FeedbackOut])
def list_all_feedback(
    symbol: Optional[str] = Query(default=None, description="Filter by symbol"),
    since: Optional[datetime] = Query(default=None, description="ISO datetime lower bound"),
    until: Optional[datetime] = Query(default=None, description="ISO datetime upper bound"),
    limit: int = Query(default=500, ge=1, le=2000),
    store: FeedbackStore = Depends(get_store),
) -> List[FeedbackOut]:
    try:
        return store.get_all(symbol=symbol, since=since, until=until, limit=limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/me", response_model=List[FeedbackOut])
def list_my_feedback(
    symbol: Optional[str] = Query(default=None, description="Filter by symbol"),
    limit: int = Query(default=200, ge=1, le=1000),
    user: UserClaims = Depends(get_current_user),
    store: FeedbackStore = Depends(get_store),
) -> List[FeedbackOut]:
    """Return feedback for the authenticated user (derived from JWT, not path param)."""
    try:
        return store.get_by_user(user_id=user.id, symbol=symbol, limit=limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
