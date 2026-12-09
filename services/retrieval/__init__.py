"""
Tier-2 FTS5 Retrieval Package — P1.8.8
----------------------------------------
Exports:
    classify_intent(user_msg) -> IntentResult
    search_news(query, tickers, since_hours) -> list[dict]
    search_filings(query, ticker, since_days) -> list[dict]
    lookup_definition(term) -> list[dict]
    fuse_results(chunks, user_tickers) -> list[dict]
"""

from services.retrieval.router import classify_intent, IntentResult
from services.retrieval.tier2_search import search_news, search_filings, lookup_definition
from services.retrieval.fusion import fuse_results

__all__ = [
    "classify_intent",
    "IntentResult",
    "search_news",
    "search_filings",
    "lookup_definition",
    "fuse_results",
]
