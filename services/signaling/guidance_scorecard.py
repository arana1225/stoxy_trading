"""Guidance-vs-actual scorecard (Stage D).

Assembles management's stated guidance (from concall transcripts, cited) alongside
the company's reported actuals (ROE / ROCE / revenue & profit 3y CAGR / net margin
when reliably available). The LLM composes the "guided X, delivered Y" comparison
from this — guidance is qualitative prose, so we cite it rather than fabricate a
structured number table. SEBI-safe: factual comparison, never a verdict.

Public API
----------
    build_guidance_scorecard(symbol, max_passages=6) -> dict
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("stoxy.signaling.guidance_scorecard")

# Guidance-flavoured query: search_concall ORs these content words over transcripts.
_GUIDANCE_QUERY = "guidance outlook target expect margin revenue growth demand deal pipeline FY"


def _actuals(symbol: str) -> dict:
    """Reported actuals from the fundamentals features. {} on any error."""
    try:
        from core.config import load_stocks_config
        from services.digest.symbol_digest import _load_features, _safe

        df = _load_features(symbol, load_stocks_config())
        if df is None or getattr(df, "empty", True):
            return {}
        row = df.iloc[-1]

        def g(col: str):
            return _safe(row.get(col)) if col in df.columns else None

        out: dict[str, Any] = {
            "roe_pct": g("scrn_roe"),
            "roce_pct": g("scrn_roce"),
            "revenue_cagr_3y_pct": g("scrn_revenue_cagr_3y"),
            "profit_cagr_3y_pct": g("scrn_profit_cagr_3y"),
        }
        nm = g("fund_net_margin")
        if nm is not None and 0.0 <= float(nm) <= 1.0:  # fraction → percent
            out["net_margin_pct"] = round(float(nm) * 100, 2)
        return {k: v for k, v in out.items() if v is not None}
    except Exception as exc:
        logger.warning("guidance_scorecard actuals failed (%s): %s", symbol, exc)
        return {}


def build_guidance_scorecard(symbol: str, max_passages: int = 6) -> dict:
    """Guidance passages (cited) + reported actuals for a symbol."""
    symbol = (symbol or "").upper().strip()
    passages: list[dict] = []
    try:
        from services.retrieval.tier2_search import search_concall
        rows = search_concall(_GUIDANCE_QUERY, ticker=symbol, top_k=max_passages)
        passages = [
            {
                "chunk_id": r.get("chunk_id"),
                "excerpt": r.get("excerpt"),
                "published_at": r.get("published_at"),
            }
            for r in rows
            if r.get("excerpt")
        ]
    except Exception as exc:
        logger.warning("guidance_scorecard concall lookup failed (%s): %s", symbol, exc)

    return {
        "symbol": symbol,
        "has_transcripts": bool(passages),
        "guidance_passages": passages,
        "actuals": _actuals(symbol),
    }
