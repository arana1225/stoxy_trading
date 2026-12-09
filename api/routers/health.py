# api/routers/health.py
from fastapi import APIRouter

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/")
def health():
    return {
        "status": "ok",
        "predict": "ready",
        "top_picks": "ready",
        "models": "loaded"
    }
