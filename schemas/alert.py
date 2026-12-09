# schemas/alerts.py

from pydantic import BaseModel, ConfigDict


class AlertBase(BaseModel):
    symbol: str
    target_price: float


class AlertCreate(AlertBase):
    pass


class AlertResponse(AlertBase):
    id: int

    model_config = ConfigDict(from_attributes=True)
