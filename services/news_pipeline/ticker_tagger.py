"""Deterministic NSE company-name → ticker tagger (Part 1 Fix 1).

Why this exists
---------------
The news entity extractor used to be LLM-primary with a 50-symbol *exact-ticker*
regex as its only offline fallback, and the repo had no company-name → ticker map.
News writes "Infosys" / "Tata Consultancy", not "INFY" / "TCS", so 95% of fresh
rows landed untagged. This module matches company NAMES + curated aliases against
title + excerpt deterministically (no LLM, no network), so tagging works on every
run and is testable.

The same alias map powers query expansion in Tier-2 retrieval (symbol → company
names), so a "TCS" question can full-text match a "Tata Consultancy" headline.

Public API
----------
    tag(title, excerpt="") -> list[str]      # tickers found, deduped, order-stable
    aliases_for(ticker) -> list[str]         # readable aliases for query expansion
    load_alias_map() -> dict[str, str]       # normalised_alias -> TICKER (cached)
"""
from __future__ import annotations

import functools
import json
import logging
import re
from pathlib import Path

logger = logging.getLogger("stoxy.news_pipeline.ticker_tagger")

_ALIAS_PATH = Path(__file__).parent.parent.parent / "config" / "company_aliases.json"

# Legal-suffix tokens stripped from both aliases and input text so "Wipro Limited"
# matches the "Wipro" alias. Kept deliberately small — never strip semantically
# meaningful words like "Bank", "Industries", "Finance", "Power".
_SUFFIX_TOKENS = {"ltd", "limited", "plc", "inc"}


def _normalize(text: str) -> str:
    """Lowercase, expand '&', drop punctuation, strip legal suffixes, collapse ws."""
    s = (text or "").lower()
    s = s.replace("&", " and ")
    # punctuation → space (keeps alphanumerics and spaces)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    tokens = [t for t in s.split() if t and t not in _SUFFIX_TOKENS]
    return " ".join(tokens)


@functools.lru_cache(maxsize=1)
def _raw_map() -> dict[str, list[str]]:
    """Ticker -> raw (un-normalised) alias list, from config. {} on any error."""
    try:
        data = json.loads(_ALIAS_PATH.read_text())
    except Exception as exc:  # missing/corrupt config must not crash ingestion
        logger.warning("company_aliases.json load failed: %s", exc)
        return {}
    return {
        tic: list(aliases)
        for tic, aliases in data.items()
        if not tic.startswith("_") and isinstance(aliases, list)
    }


@functools.lru_cache(maxsize=1)
def load_alias_map() -> dict[str, str]:
    """normalised_alias -> TICKER. Longer normalised aliases are matched first."""
    out: dict[str, str] = {}
    for tic, aliases in _raw_map().items():
        for alias in aliases:
            na = _normalize(alias)
            if not na:
                continue
            # First writer wins on collision; log so curation conflicts surface.
            if na in out and out[na] != tic:
                logger.warning("alias collision: %r -> %s and %s", na, out[na], tic)
                continue
            out[na] = tic
    return out


@functools.lru_cache(maxsize=1)
def _compiled_aliases() -> list[tuple[str, re.Pattern, str]]:
    """(normalised_alias, word-boundary pattern, ticker) sorted longest-first."""
    items = sorted(load_alias_map().items(), key=lambda kv: len(kv[0]), reverse=True)
    return [(na, re.compile(rf"\b{re.escape(na)}\b"), tic) for na, tic in items]


def tag(title: str, excerpt: str = "") -> list[str]:
    """Return NSE tickers mentioned in title + excerpt (deduped, order-stable).

    Longest alias matches first and its span is consumed, so "HDFC Life" tags
    HDFCLIFE without bare "HDFC" also tagging HDFCBANK.
    """
    text = _normalize(f"{title or ''} {excerpt or ''}")
    if not text:
        return []
    # Mutable working buffer; matched spans are blanked so shorter sub-aliases
    # nested inside a longer match cannot re-match.
    buf = list(text)
    found: list[str] = []
    seen: set[str] = set()
    for _na, pat, tic in _compiled_aliases():
        for m in pat.finditer("".join(buf)):
            if tic not in seen:
                seen.add(tic)
                found.append(tic)
            for i in range(m.start(), m.end()):
                buf[i] = " "
    return found


def aliases_for(ticker: str) -> list[str]:
    """Readable aliases for a ticker (query expansion). [] if unknown."""
    return list(_raw_map().get((ticker or "").upper(), []))
