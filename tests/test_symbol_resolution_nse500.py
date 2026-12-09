"""The chat symbol gate must resolve the full NSE-500 (company names + tickers), not
just a hardcoded ~45. `_extract_symbol_from_messages` gates the good/bad Stock Snapshot
card, key-metrics, and factor panels; when it returns None for a stock the user clearly
asked about, they get prose data with no positive/negative read. This layers the tested
ticker_tagger alias map (names → ticker) + full-universe uppercase-ticker matching under
the existing curated set — while definitional/anaphora-free queries still resolve to None
(no leak, preserving test_multiturn_anaphora contracts).
"""
from __future__ import annotations

import pytest

from services.assistant.orchestrator import _extract_symbol_from_messages as extract

pytestmark = [pytest.mark.unit]


def _u(content):
    return {"role": "user", "content": content}


@pytest.mark.parametrize(
    "text,expected",
    [
        ("how is tata motors doing", "TATAMOTORS"),   # company name → ticker (alias)
        ("tell me about persistent systems", "PERSISTENT"),
        ("is polycab a good stock", "POLYCAB"),
        ("what about DIXON", "DIXON"),                # raw ticker, uppercase
        ("how is reliance doing", "RELIANCE"),         # curated set still works
    ],
)
def test_resolves_nse500_names_and_tickers(text, expected):
    assert extract([_u(text)]) == expected


@pytest.mark.parametrize(
    "text",
    [
        "what is P/E?",
        "explain diversification",
        "how do I read a balance sheet?",
        "what is a good dividend yield?",
    ],
)
def test_definitional_queries_resolve_to_none(text):
    # No company named, no anaphor → must not resolve to any stock (no leak).
    assert extract([_u(text)]) is None
