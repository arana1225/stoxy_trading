# schemas/dashboard.py

from pydantic import BaseModel
from typing import Optional, List
from typing import Optional


class DashboardSummary(BaseModel):
    window_days: int
    total_predictions: int
    correct_predictions: int
    accuracy: Optional[float] = None


class ModelPerformanceEntry(BaseModel):
    model_name: str
    version: int
    horizon: str
    accuracy: float
    pass_fail: str
    threshold: float
    run_at: Optional[str] = None


class DashboardResponse(BaseModel):
    generated_at: str
    summary: DashboardSummary
    model_performance: List[ModelPerformanceEntry]
