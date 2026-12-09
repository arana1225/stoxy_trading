"""
Entity Extractor — P1.8.7
---------------------------
Haiku 4.5 entity extraction from news titles/excerpts.
Extracts: tickers[], sectors[], event_type.

Batches up to 50 items per LLM call to minimize cost.
Falls back to empty extraction if LLM unavailable.

Public API
----------
    extract_entities(items: list[dict]) -> list[dict]
    Each item must have: title, excerpt
    Returns each item augmented with: tickers, sectors, event_type
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

logger = logging.getLogger("stoxy.news_pipeline.entity_extractor")

_BATCH_SIZE = 50

# Prompt for batch entity extraction
_EXTRACT_PROMPT = """You are an Indian stock market entity extractor.
For each numbered news item below, extract:
- tickers: NSE ticker symbols mentioned (e.g. ["RELIANCE", "INFY"]); empty list if none
- sectors: sectors mentioned (e.g. ["Banking", "IT"]); empty list if none
- event_type: one of: earnings | dividend | merger | demerger | board_meeting | regulatory | macro | general

Return a JSON array with one object per item, in the same order.
Format: [{{"tickers": [...], "sectors": [...], "event_type": "..."}}]

Items:
{items_text}

Return only the JSON array, no markdown."""

_KNOWN_TICKERS = {
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK",
    "KOTAKBANK", "BAJFINANCE", "LT", "WIPRO", "HCLTECH", "TECHM", "ITC",
    "HINDUNILVR", "ASIANPAINT", "MARUTI", "TATAMOTORS", "TATASTEEL", "ADANIENT",
    "ADANIPORTS", "ADANIGREEN", "APOLLOHOSP", "SUNPHARMA", "DRREDDY", "CIPLA",
    "DIVISLAB", "NTPC", "POWERGRID", "ONGC", "COALINDIA", "BPCL", "TITAN",
    "ULTRACEMCO", "NESTLEIND", "BRITANNIA", "DMART", "ZOMATO", "NYKAA",
    "PAYTM", "IRCTC", "BAJAJFINSV", "HEROMOTOCO", "EICHERMOT", "GRASIM",
    "JSWSTEEL", "HINDALCO", "VEDL", "INDUSINDBK", "UPL", "TATACONSUM",
}

_TICKER_PATTERN = re.compile(
    r"\b(" + "|".join(sorted(_KNOWN_TICKERS, key=len, reverse=True)) + r")\b"
)


def _regex_extract_tickers(text: str) -> list[str]:
    """Fast regex fallback for ticker extraction."""
    found = _TICKER_PATTERN.findall(text.upper())
    return list(dict.fromkeys(found))  # deduplicate preserving order


def _llm_batch_extract(items: list[dict]) -> list[dict]:
    """Extract entities from a batch via Haiku 4.5."""
    try:
        from services.llm.claude_provider import complete

        items_text = "\n".join(
            f"{i+1}. {item['title']}: {item.get('excerpt', '')[:200]}"
            for i, item in enumerate(items)
        )
        raw = complete(
            _EXTRACT_PROMPT.format(items_text=items_text),
            model="claude-haiku-4-5-20251001",
            max_tokens=1500,
            temperature=0.0,
        )
        if not raw:
            raise ValueError("LLM returned None")

        # Strip markdown fences
        raw = re.sub(r"```(?:json)?", "", raw).strip()
        parsed = json.loads(raw)
        if isinstance(parsed, list) and len(parsed) == len(items):
            return parsed
        raise ValueError(f"Expected {len(items)} items, got {len(parsed)}")
    except Exception as exc:
        logger.warning("Entity extraction LLM batch failed (%s), falling back to regex", exc)
        return [
            {
                "tickers": _regex_extract_tickers(f"{item['title']} {item.get('excerpt', '')}"),
                "sectors": [],
                "event_type": "general",
            }
            for item in items
        ]


def extract_entities(items: list[dict]) -> list[dict]:
    """
    Augment a list of news items with entity extraction.

    Each input item must have: title, excerpt
    Each output item gains: tickers (list[str]), sectors (list[str]), event_type (str)

    Tickers are sourced primarily from the deterministic NSE alias matcher
    (`ticker_tagger.tag`), which needs no LLM or network — so tagging works on
    every run. The LLM batch only *enriches* sectors / event_type and may add
    extra tickers the matcher missed; its tickers are unioned in (deduped),
    never used in place of the deterministic result.
    """
    from services.news_pipeline.ticker_tagger import tag as _tag_text

    results = list(items)  # shallow copy

    # 1. Deterministic tickers — primary, LLM-independent.
    det_tickers = [
        _tag_text(it.get("title", ""), it.get("excerpt", "")) for it in items
    ]

    # 2. LLM enrichment (sectors, event_type, extra tickers) — best-effort.
    for batch_start in range(0, len(items), _BATCH_SIZE):
        batch = items[batch_start : batch_start + _BATCH_SIZE]
        extracted = _llm_batch_extract(batch)
        for i, ext in enumerate(extracted):
            idx = batch_start + i
            base = dict(results[idx])

            merged = list(det_tickers[idx])
            for t in ext.get("tickers", []) or []:
                t = str(t).upper().strip()
                if t and t not in merged:
                    merged.append(t)

            base["tickers"] = merged
            base["sectors"] = ext.get("sectors") or base.get("sectors") or []
            base["event_type"] = (
                ext.get("event_type") or base.get("event_type") or "general"
            )
            results[idx] = base

    return results
