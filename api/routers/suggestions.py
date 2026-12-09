"""Public home-page 'Try Asking' suggestions.

Unauthenticated (marketing home). Purely market-news-derived — no user data ever
enters this endpoint. Deterministic + cached daily; see services/suggestions.
"""
from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel

router = APIRouter(tags=["suggestions"])


class Suggestion(BaseModel):
    text: str
    tag: str


class SuggestionsResponse(BaseModel):
    suggestions: list[Suggestion]


@router.get("/suggestions", response_model=SuggestionsResponse)
def get_suggestions(limit: int = Query(6, ge=1, le=12)) -> SuggestionsResponse:
    """Return fresh, news-grounded suggested questions for the home page."""
    from services.suggestions.generator import get_home_suggestions

    items = get_home_suggestions(limit=limit)
    return SuggestionsResponse(suggestions=[Suggestion(**s) for s in items])
