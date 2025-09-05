from fastapi import APIRouter, Depends, HTTPException, Query
from typing import List, Optional
from datetime import datetime

from schemas.feedback import FeedbackIn, FeedbackOut
from storage.feedback_store import get_store, FeedbackStore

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


@router.get("/{user_id}", response_model=List[FeedbackOut])
def list_user_feedback(
    user_id: str,
    symbol: Optional[str] = Query(default=None, description="Filter by symbol"),
    limit: int = Query(default=200, ge=1, le=1000),
    store: FeedbackStore = Depends(get_store),
) -> List[FeedbackOut]:
    try:
        return store.get_by_user(user_id=user_id, symbol=symbol, limit=limit)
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
