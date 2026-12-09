from pydantic import BaseModel, ConfigDict
from datetime import datetime

class TradeCreate(BaseModel):
    user_id: str
    symbol: str
    entry_price: float
    quantity: int

class TradeExit(BaseModel):
    exit_price: float

class TradeResponse(BaseModel):
    id: int
    user_id: str
    symbol: str
    entry_price: float
    quantity: int
    status: str
    created_at: datetime
    exit_price: float | None = None
    profit_loss: float | None = None

    model_config = ConfigDict(from_attributes=True)
