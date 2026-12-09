"""
GET /signals/{symbol} — Phase 1 signal store reader.

Returns the latest precomputed signal scores for a symbol grouped by dimension_class:
  "technical" — momentum, trend, volatility, liquidity, coverage (from factor_scores.py)
  "core"      — momentum, valuation, quality, sentiment, insider (Phase 1 writer, coming)

SEBI compliance:
  - Scores are 0–10 numeric, neutral language only
  - No aggregate/composite score
  - No green/yellow/red semantic
  - Response carries a mandatory disclaimer note
  - Scores suppressed upstream when advice_classifier fires (orchestrator responsibility)
"""
from fastapi import APIRouter, HTTPException

from services.signals.signal_writer import get_latest_scores

router = APIRouter(prefix="/signals", tags=["signals"])

_DISCLAIMER = (
    "Signal scores describe quantitative data readings. "
    "They are not buy, sell, or hold signals."
)


@router.get("/{symbol}")
def get_signals(symbol: str):
    """
    Return precomputed signal scores for `symbol`.

    Groups dimensions by class:
      technical — trend/momentum/volatility/liquidity/coverage
      core      — valuation/quality/sentiment/insider (populated as Phase 1 writers run)

    Returns 404 when no signal data exists for the symbol.
    """
    scores = get_latest_scores(symbol.upper())
    if not scores:
        raise HTTPException(
            status_code=404,
            detail=f"No signal scores found for {symbol.upper()}. "
                   "Run write_technical_scores() to populate.",
        )
    return {**scores, "note": _DISCLAIMER}
