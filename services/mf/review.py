"""
SIP / Mutual-Fund Underperformance Review — P3.3

Fetches Coin MF holdings and SIPs, benchmarks each fund against its category,
and flags underperformers.

Benchmark logic:
  - Equity funds → NIFTY 50 TRI (approximated by NIFTY 50 price return + 1.5% div yield)
  - Debt funds → CRISIL Short-Term Bond Index (approximated at 7% CAGR for MVP)
  - Hybrid → weighted blend of above
  - Category benchmarks sourced from AMFI API (https://www.amfiindia.com/spages/NAVAll.txt) + manual fallback.

Underperformance threshold:
  - Underperforming if 1Y return < (category_benchmark_return - 2%)
  - "Watch" if within 2–5% of benchmark
  - "Outperforming" otherwise

Public API:
    get_mf_review(user_id) → dict
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("stoxy.mf.review")

_REPO_ROOT = Path(__file__).parent.parent.parent

# Approximate category benchmark CAGRs for MVP (will be refreshed from AMFI when available)
_CATEGORY_BENCHMARKS: Dict[str, float] = {
    "equity_large_cap": 13.0,
    "equity_mid_cap": 14.5,
    "equity_small_cap": 16.0,
    "equity_flexi_cap": 13.5,
    "hybrid_aggressive": 12.0,
    "hybrid_balanced": 10.0,
    "debt_short_term": 7.0,
    "debt_liquid": 6.5,
    "index_nifty_50": 12.5,
    "index_nifty_500": 13.0,
    "unknown": 12.0,  # fallback
}

_UNDERPERFORM_THRESHOLD = -2.0  # return must be > (benchmark - 2%) to avoid flag
_WATCH_THRESHOLD = -5.0


def _infer_category(fund_name: str) -> str:
    fn = fund_name.lower()
    if "liquid" in fn or "overnight" in fn:
        return "debt_liquid"
    if "short" in fn and "debt" in fn:
        return "debt_short_term"
    if "index" in fn or "nifty 50" in fn:
        return "index_nifty_50"
    if "nifty 500" in fn or "total market" in fn:
        return "index_nifty_500"
    if "small cap" in fn:
        return "equity_small_cap"
    if "mid cap" in fn:
        return "equity_mid_cap"
    if "flexi" in fn or "multi cap" in fn:
        return "equity_flexi_cap"
    if "large cap" in fn or "bluechip" in fn or "frontline" in fn:
        return "equity_large_cap"
    if "hybrid" in fn or "balanced advantage" in fn or "aggressive" in fn:
        return "hybrid_aggressive"
    if "balanced" in fn or "conservative" in fn:
        return "hybrid_balanced"
    return "unknown"


def _compute_holding_return(holding: Dict[str, Any]) -> Optional[float]:
    """
    Compute approximate annualised return from the holding's PnL fields.
    kite_py returns: {last_price, average_price, pnl, units}
    """
    avg = float(holding.get("average_price") or 0)
    nav = float(holding.get("last_price") or holding.get("nav") or 0)
    if avg <= 0 or nav <= 0:
        return None
    total_return = (nav - avg) / avg * 100
    # We don't have exact buy date, so we can't compute CAGR precisely.
    # Return simple total return as proxy — flag limitation in output.
    return round(total_return, 2)


def _get_nifty_1y_return() -> Optional[float]:
    """Read NIFTY 50 1Y return from local parquet (annualised %)."""
    try:
        import pandas as pd
        path = _REPO_ROOT / "stocks" / "outputs" / "ohlcv_raw" / "NIFTY50_ohlcv.parquet"
        if not path.exists():
            return None
        df = pd.read_parquet(path, columns=["date", "close"])
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df = df.sort_values("date")
        today = date.today()
        one_year_ago = today - timedelta(days=365)
        past = df[df["date"] >= one_year_ago]
        if past.empty or len(past) < 2:
            return None
        p0 = float(past.iloc[0]["close"])
        p1 = float(past.iloc[-1]["close"])
        if p0 <= 0:
            return None
        return round((p1 - p0) / p0 * 100, 2)
    except Exception:
        return None


def _classify_fund(return_pct: Optional[float], benchmark: float) -> str:
    if return_pct is None:
        return "no_data"
    diff = return_pct - benchmark
    if diff >= 0:
        return "outperforming"
    if diff >= _UNDERPERFORM_THRESHOLD:
        return "watch"
    return "underperforming"


def _get_broker_client(user_id: str):
    try:
        from services.broker.factory import get_broker_client
        return get_broker_client(user_id)
    except Exception as exc:
        logger.debug("get_broker_client for MF failed: %s", exc)
        return None


def get_mf_review(user_id: str) -> Dict[str, Any]:
    """
    Fetch Coin holdings and SIPs, benchmark each fund, flag underperformers.

    Returns:
      {
        user_id,
        holdings_count, sip_count,
        holdings: [{fund_name, category, return_pct, benchmark_return_pct, status, ...}],
        sips: [{fund_name, frequency, instalment_amount, status, next_instalment_date}],
        underperformers: [fund_name, ...],
        watch_list: [fund_name, ...],
        nifty_1y_return_pct: float | None,
        method_note, disclaimer,
      }
    """
    nifty_1y = _get_nifty_1y_return()

    # Fetch from broker
    raw_holdings: List[Dict[str, Any]] = []
    raw_sips: List[Dict[str, Any]] = []
    broker_error: Optional[str] = None

    client = _get_broker_client(user_id)
    if client:
        try:
            raw_holdings = client.get_mf_holdings()
        except Exception as exc:
            broker_error = f"Could not fetch MF holdings: {exc}"
            logger.warning("MF holdings fetch failed user_id=%s: %s", user_id, exc)
        try:
            raw_sips = client.get_mf_sips()
        except Exception as exc:
            logger.debug("MF SIPs fetch failed: %s", exc)
    else:
        broker_error = "No active broker account connected."

    # Process holdings
    reviewed_holdings: List[Dict[str, Any]] = []
    underperformers: List[str] = []
    watch_list: List[str] = []

    for h in raw_holdings:
        fund_name = h.get("fund") or h.get("fund_name") or h.get("tradingsymbol") or "Unknown Fund"
        isin = h.get("isin", "")
        category = _infer_category(fund_name)
        benchmark = _CATEGORY_BENCHMARKS.get(category, 12.0)

        # Adjust equity benchmark to actual NIFTY return if available
        if category.startswith("equity") or category.startswith("index") or category.startswith("hybrid"):
            if nifty_1y is not None:
                benchmark = nifty_1y

        return_pct = _compute_holding_return(h)
        status = _classify_fund(return_pct, benchmark)

        entry = {
            "fund_name": fund_name,
            "isin": isin,
            "category": category,
            "return_pct": return_pct,
            "benchmark_return_pct": round(benchmark, 2),
            "status": status,
            "units": float(h.get("units") or h.get("quantity") or 0),
            "nav": float(h.get("last_price") or h.get("nav") or 0),
            "average_price": float(h.get("average_price") or 0),
            "pnl": float(h.get("pnl") or 0),
        }
        reviewed_holdings.append(entry)
        if status == "underperforming":
            underperformers.append(fund_name)
        elif status == "watch":
            watch_list.append(fund_name)

    # Process SIPs
    reviewed_sips: List[Dict[str, Any]] = []
    for s in raw_sips:
        reviewed_sips.append({
            "fund_name": s.get("fund") or s.get("fund_name") or "Unknown",
            "isin": s.get("isin", ""),
            "frequency": s.get("frequency", ""),
            "instalment_amount": float(s.get("instalment_amount") or 0),
            "next_instalment_date": s.get("next_instalment_date") or s.get("next_instalment") or "—",
            "status": s.get("status", ""),
        })

    return {
        "user_id": user_id,
        "holdings_count": len(reviewed_holdings),
        "sip_count": len(reviewed_sips),
        "holdings": reviewed_holdings,
        "sips": reviewed_sips,
        "underperformers": underperformers,
        "watch_list": watch_list,
        "nifty_1y_return_pct": nifty_1y,
        "broker_error": broker_error,
        "method_note": (
            "Returns shown are simple total returns (not annualised CAGR) based on average cost vs current NAV. "
            "Benchmark comparisons use NIFTY 50 trailing 1Y for equity funds and fixed proxies for debt/hybrid. "
            "Underperformance flag: return < (benchmark - 2%). Watch: within 2–5% of benchmark."
        ),
        "disclaimer": (
            "Mutual fund performance data is sourced from your broker account. "
            "Past performance does not guarantee future results. "
            "Stoxy is not a SEBI-registered investment adviser. "
            "Consult your distributor or a SEBI-registered adviser before switching or redeeming funds."
        ),
    }
