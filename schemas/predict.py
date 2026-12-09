# schemas/predict.py

from pydantic import BaseModel
from typing import Dict, Any, Optional
from typing import Optional


class PredictionResponse(BaseModel):
    symbol: str
    as_of: str
    profile: str

    direction: Optional[str] = None
    confidence_score: Optional[float] = None
    calibrated_confidence: Optional[float] = None
    uncertainty: Optional[bool] = None

    current_price: Optional[float] = None
    next_day_close: Optional[float] = None
    multi_day_close: Dict[str, float] = {}
    horizon_details: Dict[str, Any] = {}

    recommendations: Dict[str, Any] = {}
    explanation: Optional[str] = None

    # Raw model payload (debug / internal)
    raw_payload: Dict[str, Any] = {}
