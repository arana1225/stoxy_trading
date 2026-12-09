# schemas/top_picks.py

from pydantic import BaseModel
from typing import Optional, List
from typing import Optional


class TopPick(BaseModel):
    symbol: str
    horizon: str
    predicted_direction: Optional[str] = None
    confidence_score: Optional[float] = None
    expected_price: Optional[float] = None
    as_of: Optional[str] = None
    model_name: Optional[str] = None
    profile_used: Optional[str] = None


class TopPicksResponse(BaseModel):
    user_type: str
    profile: str
    count: int
    picks: List[TopPick]
