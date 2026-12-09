"""Deterministic multi-symbol comparison for chat (B04).

The benchmark's flagship miss: "compare TCS / INFY / HCL on P/E, ROE, …" returned
"unable to retrieve". Root cause was reliability, not coverage — the LLM had to
fan out get_symbol_digest across several agentic rounds (fragile under Gemini's
follow-up turns) and abandoned when any single digest degraded.

Fix: one server-side call that fans out across symbols in parallel, reusing the
digest's cheap ON-DISK helpers (price + fundamentals from the feature parquet),
and returns a structured table the UI renders VERBATIM. The exact figures never
depend on the LLM transcribing them.

Metric set is deliberately limited to the metrics that are *reliable* in the
current data: price, 1-day change, P/E (scrn_pe), ROE (scrn_roe), net margin
(fund_net_margin), and debt/equity (fund_debt_to_equity). Revenue/EPS-growth
columns (fund_*_yoy) are intentionally excluded — they are contaminated in the
current fundamentals (e.g. TCS fund_revenue_yoy ≈ 3.17) and surfacing them would
be worse than omitting them. They return once the clean fundamentals ingestion
lands.

Per-metric ``best`` is a FACTUAL extremum (lowest P/E, highest ROE) — data, not a
verdict. There is no aggregate winner, no "better stock", and no buy/sell field:
that is the SEBI line, and it stays uncrossed.

    build_comparison(symbols)            -> dict | None   (disk fan-out)
    assemble_comparison(per_symbol_rows) -> dict | None   (pure, testable)
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

import numpy as np

logger = logging.getLogger("stoxy.signaling.comparison")

# (key, label, fmt, better)  better ∈ {"low", "high", None}
#   fmt mirrors key_metrics: "inr" | "signed_pct" | "pct" | "ratio"
_COMPARE_METRICS: List[tuple] = [
    ("close", "Last close", "inr", None),
    ("change_1d", "1-day change", "signed_pct", None),
    ("pe", "P/E", "ratio", "low"),
    ("roe", "ROE", "pct", "high"),
    ("net_margin", "Net margin", "pct", "high"),
    ("debt_equity", "Debt/Equity", "ratio", "low"),
    # Bank-specific (B05): surfaced only when lenders carry them (None → row dropped).
    ("nim", "Net interest margin", "pct", "high"),
    ("gross_npa", "Gross NPA", "pct", "low"),
    ("net_npa", "Net NPA", "pct", "low"),
    ("car", "Capital adequacy", "pct", "high"),
]

_MAX_SYMBOLS = 5


def _num(value: Any) -> Optional[float]:
    """A finite float, or None — values are copied straight from the source."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if np.isfinite(f) else None


def assemble_comparison(per_symbol: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Build the comparison table from already-extracted per-symbol metric rows.

    Pure (no I/O) so it is deterministically testable. Each input row:
        {"symbol": str, "sector": str|None, "as_of": str|None,
         "values": {metric_key: float|None, ...}}

    Returns None when fewer than two symbols are present (nothing to compare).
    Metric rows with no value for any symbol are omitted. ``best`` per metric is
    the symbol holding the extremum in the metric's ``better`` direction, or None
    for direction-less metrics (price, 1-day change) and ties.
    """
    rows = [r for r in (per_symbol or []) if r and r.get("symbol")]
    if len(rows) < 2:
        return None

    symbols = list(dict.fromkeys(str(r["symbol"]).upper() for r in rows))
    by_symbol = {str(r["symbol"]).upper(): r for r in rows}

    metrics: List[Dict[str, Any]] = []
    for key, label, fmt, better in _COMPARE_METRICS:
        values: Dict[str, Optional[float]] = {}
        for sym in symbols:
            values[sym] = _num((by_symbol[sym].get("values") or {}).get(key))

        present = {s: v for s, v in values.items() if v is not None}
        if not present:
            continue  # no symbol has this metric — drop the empty row

        best: Optional[str] = None
        if better in ("low", "high") and len(present) >= 2:
            ordered = sorted(present.items(), key=lambda kv: kv[1], reverse=(better == "high"))
            top_sym, top_val = ordered[0]
            # Only mark a 'best' when it is a strict, unambiguous extremum.
            if ordered[1][1] != top_val:
                best = top_sym

        metrics.append({
            "key": key,
            "label": label,
            "fmt": fmt,
            "better": better,
            "values": values,
            "best": best,
        })

    if not metrics:
        return None

    as_of = next((r.get("as_of") for r in rows if r.get("as_of")), None)
    sectors = list(dict.fromkeys(r.get("sector") for r in rows if r.get("sector")))
    same_sector = sectors[0] if len(sectors) == 1 else None

    return {
        "symbols": symbols,
        "sector": same_sector,
        "as_of": as_of,
        "metrics": metrics,
        "note": (
            "Per-metric highlight marks the factual extremum (lowest P/E, highest "
            "ROE) — not an overall verdict. Figures are end-of-day."
        ),
    }


# ---------------------------------------------------------------------------
# Disk fan-out (reliable, parallel, on-disk first)
# ---------------------------------------------------------------------------

def _extract_metrics(symbol: str) -> Dict[str, Any]:
    """Pull the comparison metric set for one symbol from the feature parquet.

    Reuses the digest's on-disk helpers (no LLM, no network for covered names).
    Falls back to the lite (yfinance) digest for uncovered symbols so a name
    outside the feature universe still appears in the table with whatever it has.
    Never raises — returns {"symbol", "values": {}} on total failure.
    """
    sym = symbol.upper()
    try:
        from core.config import load_stocks_config
        from services.digest.symbol_digest import _load_features, _price_action, _fundamentals

        cfg = load_stocks_config()
        df = _load_features(sym, cfg)
        if df is not None and not df.empty:
            from services.digest.symbol_digest import _bank_metrics
            pa = _price_action(df, cfg)
            fund = _fundamentals(df)
            row = df.iloc[-1]
            # Net margin lives as a fraction in fund_net_margin → percent.
            net_margin = None
            if "fund_net_margin" in df.columns:
                nm = _num(row.get("fund_net_margin"))
                if nm is not None and -1.0 <= nm <= 1.0:
                    net_margin = round(nm * 100, 2)
            bank = _bank_metrics(df)  # {} for non-lenders
            values = {
                "close": _num(pa.get("close")),
                "change_1d": _num(pa.get("return_1d_pct")),
                "pe": _num(fund.get("pe_ratio")),
                "roe": _num(fund.get("roe")),
                "net_margin": net_margin,
                # D/E is not meaningful for deposit-funded banks — drop it when the
                # row is a lender (bank metrics replace it).
                "debt_equity": None if bank else _num(fund.get("debt_equity")),
                "nim": bank.get("nim"),
                "gross_npa": bank.get("gross_npa"),
                "net_npa": bank.get("net_npa"),
                "car": bank.get("car"),
            }
            return {
                "symbol": sym,
                "sector": str(row.get("sector") or "") or None,
                "as_of": pa.get("as_of_date"),
                "covered": True,
                "values": values,
            }
    except Exception as exc:  # noqa: BLE001
        logger.debug("comparison _extract_metrics(%s) on-disk failed: %s", sym, exc)

    # Uncovered (or read failure): lite digest gives at least price + P/E + ROE.
    try:
        from services.digest.symbol_digest import build_lite_digest
        lite = build_lite_digest(sym)
        pa = (lite or {}).get("price_action") or {}
        fund = (lite or {}).get("fundamentals") or {}
        if pa or fund:
            return {
                "symbol": sym,
                "sector": ((lite or {}).get("sector_context") or {}).get("sector"),
                "as_of": pa.get("as_of_date"),
                "covered": False,
                "values": {
                    "close": _num(pa.get("close")),
                    "change_1d": _num(pa.get("return_1d_pct")),
                    "pe": _num(fund.get("pe_ratio")),
                    "roe": _num(fund.get("roe")),
                    "net_margin": None,
                    "debt_equity": _num(fund.get("debt_equity")),
                },
            }
    except Exception as exc:  # noqa: BLE001
        logger.debug("comparison _extract_metrics(%s) lite fallback failed: %s", sym, exc)

    return {"symbol": sym, "sector": None, "as_of": None, "covered": False, "values": {}}


def build_comparison(symbols: List[str], max_symbols: int = _MAX_SYMBOLS) -> Optional[Dict[str, Any]]:
    """Fan out across symbols (parallel, on-disk first) and assemble the table.

    Deterministic and reliable: one call, no agentic multi-round fragility.
    Returns None when fewer than two distinct resolvable symbols are supplied.
    """
    clean = list(dict.fromkeys(
        str(s).upper().strip() for s in (symbols or []) if s and str(s).strip()
    ))[:max_symbols]
    if len(clean) < 2:
        return None

    workers = min(len(clean), 5)
    try:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="cmp") as ex:
            rows = list(ex.map(_extract_metrics, clean))
    except Exception as exc:  # noqa: BLE001
        logger.warning("build_comparison fan-out failed: %s", exc)
        rows = [_extract_metrics(s) for s in clean]

    return assemble_comparison(rows)


def comparison_panel_from_tool_data(tool_data: dict) -> Optional[Dict[str, Any]]:
    """Pull the comparison table out of a completed turn's tool_data.

    The compare_symbols tool result is already panel-shaped, so the orchestrator
    just locates it (mirrors key_metrics/strategy_signals) and returns it for the
    UI to render verbatim. Returns None when the tool was not called this turn.
    """
    for key, val in (tool_data or {}).items():
        if "compare_symbols" not in key or not isinstance(val, dict):
            continue
        if val.get("symbols") and val.get("metrics"):
            return val
    return None
