from pydantic import BaseModel, Field, field_validator
from typing import Optional, Dict, Any, Literal
from datetime import datetime

ActionLiteral = Literal["view", "followed", "ignored", "overrode"]
DecisionLiteral = Literal["buy", "sell", "hold", "no_trade"]


class FeedbackIn(BaseModel):
    user_id: str = Field(..., description="App user id")
    symbol: str = Field(..., description="Ticker symbol, e.g. TCS")
    action: ActionLiteral = Field(..., description="What the user did with the signal")
    decision: DecisionLiteral = Field(..., description="User's decision")
    model_decision: DecisionLiteral = Field(..., description="Model's suggested decision")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Model confidence 0-1")
    price_at_decision: float = Field(..., gt=0, description="Market price when user decided")
    horizon_days: int = Field(..., gt=0, description="Target horizon in trading days")
    notes: Optional[str] = Field(None, description="Optional free text")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Arbitrary extra context")

    @field_validator("symbol")
    @classmethod
    def upper_symbol(cls, v: str) -> str:
        return v.strip().upper()


class FeedbackOut(FeedbackIn):
    id: int
    created_at: datetime
