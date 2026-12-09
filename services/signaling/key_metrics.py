"""Deterministic key-metrics block for chat.

Generalizes the C1 lesson: the high-stakes numbers a user asks about — price,
1-day change, P/E, RSI, ROE, dividend yield — are extracted VERBATIM from the
`get_symbol_digest` tool result and rendered by the UI, so the exact value never
depends on the LLM transcribing it correctly in prose. Each metric carries its
own as-of/source (the "every number is traceable" principle) and there is NO
verdict/signal field — this is data, not a recommendation.

    build_key_metrics(tool_data, symbol) -> dict | None

Returns None when there is no digest in tool_data to ground the metrics in, so
the caller simply renders nothing.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

logger = logging.getLogger("stoxy.signaling.key_metrics")


@dataclass
class KeyMetric:
    key: str
    label: str
    value: float
    unit: Optional[str]    # "₹" | "%" | None
    fmt: str               # "inr" | "pct" | "signed_pct" | "ratio" — UI formatting hint
    source: str            # short provenance label, e.g. "EOD close"
    as_of: Optional[str]   # the data's own date
    note: Optional[str] = None  # freshness caveat (e.g. stale fundamentals)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
            "fmt": self.fmt,
            "source": self.source,
            "as_of": self.as_of,
            "note": self.note,
        }


def _num(value: Any) -> Optional[float]:
    """A finite float, or None — values are copied straight from the tool result."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _find_digest(tool_data: dict, symbol: str) -> Optional[dict]:
    """Locate the get_symbol_digest result for `symbol` in tool_data.

    Prefers an exact symbol match; falls back to the first digest-shaped result
    (has price_action or fundamentals) so a degraded digest still surfaces metrics.
    """
    sym = (symbol or "").upper()
    fallback: Optional[dict] = None
    for key, val in (tool_data or {}).items():
        if not isinstance(val, dict):
            continue
        if "get_symbol_digest" not in key and "get_digest" not in key:
            continue
        if not (val.get("price_action") or val.get("fundamentals")):
            continue
        if str(val.get("symbol", "")).upper() == sym:
            return val
        if fallback is None:
            fallback = val
    return fallback


def build_key_metrics(tool_data: dict, symbol: str) -> Optional[dict]:
    """Return a deterministic, traceable metrics block for `symbol`, or None.

    Every value is copied verbatim from the digest tool result; None values are
    omitted (never invented). No verdict/signal field is ever included.
    """
    digest = _find_digest(tool_data, symbol)
    if digest is None:
        return None

    pa = digest.get("price_action") or {}
    fund = digest.get("fundamentals") or {}
    ti = digest.get("technical_indicators") or {}
    div = digest.get("dividends") or {}

    price_asof = pa.get("as_of_date")
    fund_asof = fund.get("as_of")
    fund_note = fund.get("staleness_note") if fund.get("is_stale_vs_price") else None

    metrics: List[KeyMetric] = []

    close = _num(pa.get("close"))
    if close is not None:
        metrics.append(KeyMetric(
            "price", "Last close", close, "₹", "inr", "EOD close", price_asof,
        ))

    chg = _num(pa.get("return_1d_pct"))
    if chg is not None:
        metrics.append(KeyMetric(
            "change_1d", "1-day change", chg, "%", "signed_pct", "EOD close", price_asof,
        ))

    pe = _num(fund.get("pe_ratio"))
    if pe is not None:
        metrics.append(KeyMetric(
            "pe", "P/E", pe, None, "ratio", "Fundamentals", fund_asof, fund_note,
        ))

    rsi = _num(ti.get("rsi_14"))
    if rsi is not None:
        metrics.append(KeyMetric(
            "rsi", "RSI (14)", rsi, None, "ratio", "Daily indicators", price_asof,
        ))

    roe = _num(fund.get("roe"))
    if roe is not None:
        metrics.append(KeyMetric(
            "roe", "ROE", roe, "%", "pct", "Fundamentals", fund_asof, fund_note,
        ))

    # Dividend yield: prefer the dedicated (band-checked) dividends block, then
    # the fundamentals fallback. Both are already unit-safe percentages.
    dy = _num(div.get("yield_pct"))
    dy_asof = div.get("as_of")
    if dy is None:
        dy = _num(fund.get("dividend_yield"))
        dy_asof = fund_asof
    if dy is not None:
        metrics.append(KeyMetric(
            "dividend_yield", "Dividend yield", dy, "%", "pct", "Fundamentals", dy_asof,
        ))

    if not metrics:
        return None

    return {
        "symbol": digest.get("symbol") or symbol,
        "as_of": price_asof,
        "metrics": [m.to_dict() for m in metrics],
    }
