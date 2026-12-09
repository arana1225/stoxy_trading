"""
Portfolio Decomposer
--------------------

Given a portfolio (symbol → notional_inr), compute:

1. **NIFTY50 beta** per symbol — 60-day OLS beta of stock daily log-returns
   vs actual ^NSEI index log-returns downloaded via yfinance.
   Falls back gracefully if the index fetch fails (network outage, etc.),
   returning beta=None with a note in the response.

2. **Sector exposure** — static NSE sector map for the NIFTY50 universe.
   Concentration by sector as % of total portfolio notional.

3. **Concentration warnings**
   - Single-stock weight > 10% of portfolio → HIGH_CONCENTRATION
   - Single-sector weight > 30%             → SECTOR_CONCENTRATION
   - Top-5 stocks > 60% of portfolio        → PORTFOLIO_CONCENTRATION

4. **Vol-of-vol (regime sensitivity)** — cross-sectional coefficient of variation
   of 21-day realized volatility across held symbols.

5. **Portfolio-level metrics**
   - Weighted-average beta
   - Estimated portfolio daily vol (sqrt of sum of (w_i × σ_i)^2 under
     diagonal covariance approximation — fast, explainable, slightly optimistic)
   - 95% 1-day VaR estimate: 1.645 × portfolio_daily_vol × total_notional
"""

import os
import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from core.config import load_stocks_config
from core.logging_utils import setup_logging
from core.sector_taxonomy import get_sector_map as _get_sector_map
from core.sector_taxonomy import get_market_cap_tier_map as _get_market_cap_tier_map

logger = setup_logging("stoxy.risk.decomposer")


# ----------------------------------------------------------------
# Sector map — loaded once from stocks/config/sector_map.yaml
# via core.sector_taxonomy (single source of truth). Preserves
# the SECTOR_MAP symbol for back-compat with existing importers
# (sector_rotation strategy, etc).
# ----------------------------------------------------------------

SECTOR_MAP: Dict[str, str] = _get_sector_map()

# Market-cap tier from taxonomy — populated for auto-classified symbols.
# NIFTY50 symbols are covered by _LARGE_CAP/_MID_CAP frozensets instead.
_MKTCAP_FROM_TAXONOMY: Dict[str, str] = _get_market_cap_tier_map()

_BETA_WINDOW  = 60      # trading days for beta estimation
_VOL_WINDOW   = 21      # trading days for realized vol
_Z_95         = 1.6449  # 95% one-tailed z-score
_NSEI_TICKER  = "^NSEI" # Yahoo Finance symbol for NIFTY50 index


# ----------------------------------------------------------------
# Static sensitivity maps (P1.12)
# ----------------------------------------------------------------

# IT/pharma exporters: weak INR → higher INR revenues → positive
_USDINR_POSITIVE: frozenset = frozenset({
    "TCS", "INFY", "WIPRO", "HCLTECH", "TECHM", "LTIM", "MPHASIS", "COFORGE",
    "PERSISTENT", "SUNPHARMA", "DRREDDY", "CIPLA", "DIVISLAB", "AUROPHARMA",
    "BIOCON", "LUPIN",
})
# Heavy importers: weak INR → higher input costs → negative
_USDINR_NEGATIVE: frozenset = frozenset({
    "MARUTI", "TATAMOTORS", "BAJAJ-AUTO", "HEROMOTOCO", "EICHERMOT",
    "HINDALCO", "JSWSTEEL", "TATASTEEL", "SAIL",
})

# Oil producers: higher oil → higher profits → positive
_OIL_POSITIVE: frozenset = frozenset({"ONGC", "OIL", "CAIRN"})
# Oil consumers/refiners with regulated margins, or cost exposed
_OIL_NEGATIVE: frozenset = frozenset({
    "BPCL", "IOC", "HINDPETRO", "MGL", "IGL", "GAIL",
    "APOLLOTYRE", "MRF", "CEAT", "BALKRISIND",
    "INDIGO", "SPICEJET",
})

# NIFTY50 large-cap universe
_LARGE_CAP: frozenset = frozenset({
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "BHARTIARTL", "SBIN", "INFY",
    "LICI", "HINDUNILVR", "ITC", "BAJFINANCE", "LT", "HCLTECH", "MARUTI",
    "SUNPHARMA", "KOTAKBANK", "AXISBANK", "TITAN", "NTPC", "ONGC",
    "ADANIENT", "BAJAJFINSV", "WIPRO", "ULTRACEMCO", "ASIANPAINT",
    "TECHM", "JSWSTEEL", "M&M", "POWERGRID", "TATAMOTORS",
    "COALINDIA", "TATASTEEL", "ADANIPORTS", "DIVISLAB", "DRREDDY",
    "CIPLA", "HDFCLIFE", "GRASIM", "NESTLEIND", "INDUSINDBK",
    "SBILIFE", "LTIM", "TRENT", "APOLLOHOSP", "BPCL",
    "HEROMOTOCO", "EICHERMOT", "BRITANNIA", "SHRIRAMFIN", "BEL",
})
# NIFTY Next 50 / Midcap 150 representative names
_MID_CAP: frozenset = frozenset({
    "BAJAJHLDNG", "SIEMENS", "HAVELLS", "MUTHOOTFIN", "CHOLAFIN", "PIIND",
    "TORNTPHARM", "MPHASIS", "COFORGE", "PERSISTENT", "LTTS", "ATGL",
    "BERGEPAINT", "COLPAL", "DABUR", "MARICO", "GODREJCP", "PIDILITIND",
    "PAGEIND", "TATACONSUM", "DMART", "NAUKRI", "INDHOTEL", "IPCALAB",
    "VOLTAS", "ABCAPITAL", "BANKBARODA", "CANBK", "PNB", "FEDERALBNK",
    "IDFCFIRSTB", "BANDHANBNK", "AUROPHARMA", "LUPIN", "BIOCON",
    "APOLLOTYRE", "MRF", "CEAT", "BALKRISIND", "BALKRISHIND",
    "SAIL", "NMDC", "HINDZINC", "VEDL", "HINDALCO",
})


def _usdinr_sensitivity(symbol: str) -> str:
    if symbol in _USDINR_POSITIVE:
        return "positive"
    if symbol in _USDINR_NEGATIVE:
        return "negative"
    return "neutral"


def _oil_sensitivity(symbol: str) -> str:
    if symbol in _OIL_POSITIVE:
        return "positive"
    if symbol in _OIL_NEGATIVE:
        return "negative"
    return "neutral"


def _bucket_mktcap_inr(market_cap: float) -> str:
    """INR market-cap buckets (match scripts/auto_classify_sectors)."""
    if market_cap >= 200_000_000_000:      # ₹20,000 Cr
        return "large"
    if market_cap >= 50_000_000_000:       # ₹5,000 Cr
        return "mid"
    return "small"


def _derive_mktcap_tier(symbol: str, output_dir: str) -> Optional[str]:
    """Tier from market cap = latest close (ohlcv_raw) × latest shares outstanding
    (fundamentals). yfinance/Screener market cap for NSE names is INR, so the buckets
    are INR. Returns 'large'/'mid'/'small', or None when either input is unavailable."""
    try:
        ohlcv_path = os.path.join(output_dir, "ohlcv_raw", f"{symbol}_ohlcv.parquet")
        if not os.path.exists(ohlcv_path):
            return None
        odf = pd.read_parquet(ohlcv_path)
        if "close" not in odf.columns or odf.empty:
            return None
        close = pd.to_numeric(odf["close"], errors="coerce").dropna()
        if close.empty:
            return None
        last_close = float(close.iloc[-1])

        fund_path = os.path.join(output_dir, "fundamentals", f"{symbol}_fundamentals.parquet")
        if not os.path.exists(fund_path):
            return None
        fdf = pd.read_parquet(fund_path)
        shares_col = next(
            (c for c in ("Ordinary Shares Number", "Share Issued") if c in fdf.columns), None
        )
        if shares_col is None:
            return None
        shares = pd.to_numeric(fdf[shares_col], errors="coerce").dropna()
        if shares.empty:
            return None
        latest_shares = float(shares.iloc[-1])
        if last_close <= 0 or latest_shares <= 0:
            return None
        return _bucket_mktcap_inr(last_close * latest_shares)
    except Exception as exc:
        logger.debug("market-cap tier derivation failed for %s: %s", symbol, exc)
        return None


# Composition-mix bucket thresholds (Layer 1). Global defaults for v1 — documented and
# tunable; sector-relative tertiles are a later refinement. ROE is already a percent (B2).
_ROE_HIGH, _ROE_LOW = 15.0, 5.0        # high ≥15%, mid 5–15%, low <5%
_PE_CHEAP, _PE_EXPENSIVE = 15.0, 30.0  # cheap <15, fair 15–30, expensive ≥30


def _fundamentals_for_symbol(symbol: str, output_dir: str) -> Dict[str, Optional[float]]:
    """Latest ROE / P/E for a symbol from fundamentals/ (504-symbol coverage)."""
    path = os.path.join(output_dir, "fundamentals", f"{symbol}_fundamentals.parquet")
    if not os.path.exists(path):
        return {"roe": None, "pe": None}
    try:
        df = pd.read_parquet(path)
    except Exception:
        return {"roe": None, "pe": None}

    def _latest(col: str) -> Optional[float]:
        if col not in df.columns:
            return None
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        return float(s.iloc[-1]) if not s.empty else None

    return {"roe": _latest("scrn_roe"), "pe": _latest("scrn_pe")}


def _composition_mix(positions_detail: List[Dict[str, Any]], output_dir: str) -> Dict[str, Any]:
    """Notional-weighted quality (ROE) / valuation (P/E) mix + a value/quality factor tilt,
    over the fundamentals-covered subset. Coverage-aware (never implies full coverage)."""
    total = sum(p["notional_inr"] for p in positions_detail) or 1.0
    q_bucket = {"high": 0.0, "mid": 0.0, "low": 0.0}
    v_bucket = {"cheap": 0.0, "fair": 0.0, "expensive": 0.0}
    covered_q = covered_v = 0.0
    for p in positions_detail:
        f = _fundamentals_for_symbol(p["symbol"], output_dir)
        w = p["notional_inr"]
        if f["roe"] is not None:
            covered_q += w
            q_bucket["high" if f["roe"] >= _ROE_HIGH else "low" if f["roe"] < _ROE_LOW else "mid"] += w
        if f["pe"] is not None and f["pe"] > 0:
            covered_v += w
            v_bucket["cheap" if f["pe"] < _PE_CHEAP else "expensive" if f["pe"] >= _PE_EXPENSIVE else "fair"] += w

    def _pct(bucket: Dict[str, float], covered: float) -> List[Dict[str, Any]]:
        return [
            {"label": k, "weight_pct": round(v / covered * 100, 1) if covered > 0 else 0.0}
            for k, v in bucket.items()
        ]

    quality_mix = {"buckets": _pct(q_bucket, covered_q), "coverage_pct": round(covered_q / total * 100, 1)}
    valuation_mix = {"buckets": _pct(v_bucket, covered_v), "coverage_pct": round(covered_v / total * 100, 1)}
    # Factor tilt (−1..+1): quality = high-ROE share − low-ROE share; value = cheap − expensive.
    factor_tilt = {
        "quality": round(((q_bucket["high"] - q_bucket["low"]) / covered_q) if covered_q > 0 else 0.0, 2),
        "value": round(((v_bucket["cheap"] - v_bucket["expensive"]) / covered_v) if covered_v > 0 else 0.0, 2),
        "coverage_pct": round(covered_q / total * 100, 1),
    }
    return {"quality_mix": quality_mix, "valuation_mix": valuation_mix, "factor_tilt": factor_tilt}


def _market_cap_tier(symbol: str, output_dir: Optional[str] = None) -> str:
    if symbol in _LARGE_CAP:
        return "large"
    if symbol in _MID_CAP:
        return "mid"
    # Taxonomy — populated by auto_classify_sectors for small/mid-cap holdings.
    tier = _MKTCAP_FROM_TAXONOMY.get(symbol)
    if tier:
        return tier
    # Final fallback (PR-1): derive from market cap so held names beyond the static
    # lists still get a tier instead of a bare "unknown".
    if output_dir:
        derived = _derive_mktcap_tier(symbol, output_dir)
        if derived:
            return derived
    return "unknown"


# ----------------------------------------------------------------
# NIFTY50 index return fetch (cached per process run)
# ----------------------------------------------------------------

_nsei_cache: Optional[pd.Series] = None


def _naive_daily_index(s: pd.Series) -> pd.Series:
    """Coerce a return series to a tz-naive, date-normalized DatetimeIndex.

    ``ohlcv_raw`` parquets carry tz-aware (IST, +05:30) timestamps while engineered
    feature parquets and the NIFTY50 series are tz-naive. Concatenating a tz-aware
    stock series with the tz-naive market series (``_estimate_beta``) raised
    ``TypeError: Cannot join tz-naive with tz-aware DatetimeIndex``, which killed the
    whole ``/portfolio/overview`` decompose sub-call. Normalizing every return series
    to naive calendar days makes daily alignment robust regardless of the source's
    timezone or intraday time component. No-op for already-naive midnight indices."""
    idx = s.index
    if isinstance(idx, pd.DatetimeIndex):
        if idx.tz is not None:
            idx = idx.tz_localize(None)
        idx = idx.normalize()
        if not idx.equals(s.index):
            s = s.copy()
            s.index = idx
    return s


def _fetch_nifty_returns(lookback_days: int = 120) -> Optional[pd.Series]:
    """
    Download NIFTY50 index daily log-returns via yfinance.

    Cached for the lifetime of the process — avoids repeated network calls
    when decompose_portfolio() is called multiple times in a request cycle.
    Returns None if the download fails.
    """
    global _nsei_cache
    if _nsei_cache is not None:
        return _nsei_cache

    try:
        import yfinance as yf
        period = f"{lookback_days}d"
        data = yf.download(_NSEI_TICKER, period=period, progress=False, auto_adjust=True)
        if data.empty:
            logger.warning("[DECOMPOSE] ^NSEI download returned empty data")
            return None
        close = data["Close"]
        if isinstance(close, pd.DataFrame):
            close = close.iloc[:, 0]
        close = close.dropna()
        ret = np.log(close / close.shift(1)).dropna()
        ret.name = "NIFTY50"
        ret = _naive_daily_index(ret)
        _nsei_cache = ret
        logger.info("[DECOMPOSE] NIFTY50 returns loaded: %s rows", len(ret))
        return ret
    except Exception as exc:
        logger.warning("[DECOMPOSE] Failed to fetch ^NSEI: %s", exc)
        return None


def clear_nifty_cache() -> None:
    """Force re-fetch on next call. Useful in long-running services at day boundary."""
    global _nsei_cache
    _nsei_cache = None


# ----------------------------------------------------------------
# Data loading helpers
# ----------------------------------------------------------------

def _returns_from_parquet(path: str, symbol: str, date_col: str) -> Optional[pd.Series]:
    """Daily log-returns from one parquet, tolerating the date-column casing that
    differs between engineered features ('date') and ohlcv_raw ('Date')."""
    try:
        df = pd.read_parquet(path)
    except Exception as exc:
        logger.debug("Failed to read returns parquet %s: %s", path, exc)
        return None
    dcol = date_col if date_col in df.columns else next(
        (c for c in ("date", "Date", "datetime", "Datetime") if c in df.columns), None
    )
    if dcol is None or "close" not in df.columns:
        return None
    df = df[[dcol, "close"]].copy()
    df[dcol] = pd.to_datetime(df[dcol], errors="coerce")
    df = df.dropna(subset=[dcol, "close"]).sort_values(dcol)
    if df.empty:
        return None
    close = df.set_index(dcol)["close"]
    ret = np.log(close / close.shift(1)).dropna()
    if ret.empty:
        return None
    ret.name = symbol
    return _naive_daily_index(ret)


def _load_returns(symbol: str, output_dir: str, date_col: str) -> Optional[pd.Series]:
    """Load daily log-returns for a symbol.

    Primary source: engineered feature parquets (NIFTY / training universe).
    Fallback (B3): ohlcv_raw/ — covers the broader NSE-500 app universe, so held
    small/mid-caps that have no feature parquet still get a returns series (enough
    for volatility; beta needs >=30 aligned days, which short-history names lack).
    """
    candidates = [
        os.path.join(output_dir, "features", f"{symbol}_with_sentiment.parquet"),
        os.path.join(output_dir, "features", f"{symbol}_features.parquet"),
        os.path.join(output_dir, "ohlcv_raw", f"{symbol}_ohlcv.parquet"),
    ]
    for path in candidates:
        if not os.path.exists(path):
            continue
        ret = _returns_from_parquet(path, symbol, date_col)
        if ret is not None and not ret.empty:
            return ret
    return None


def _estimate_beta(
    stock_ret: pd.Series,
    market_ret: pd.Series,
    window: int = _BETA_WINDOW,
) -> float:
    """
    OLS beta on the last `window` overlapping trading days.
    Returns NaN if data is insufficient.
    """
    stock_ret = _naive_daily_index(stock_ret)
    market_ret = _naive_daily_index(market_ret)
    aligned = pd.concat([stock_ret, market_ret], axis=1).dropna().tail(window)
    if len(aligned) < max(window // 2, 10):
        return float("nan")
    x = aligned.iloc[:, 1].values   # market (NIFTY50)
    y = aligned.iloc[:, 0].values   # stock
    var_x = np.var(x, ddof=1)
    if var_x < 1e-12:
        return float("nan")
    return float(np.cov(y, x, ddof=1)[0, 1] / var_x)


def _estimate_daily_vol(stock_ret: pd.Series, window: int = _VOL_WINDOW) -> float:
    """Daily std-dev of log-returns over last `window` days."""
    tail = stock_ret.dropna().tail(window)
    if len(tail) < 5:
        return float("nan")
    return float(np.std(tail, ddof=1))


# ----------------------------------------------------------------
# Main decomposer
# ----------------------------------------------------------------

def decompose_portfolio(
    positions: Dict[str, float],
    *,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Compute risk decomposition for a portfolio.

    Parameters
    ----------
    positions : {symbol: notional_inr}  e.g. {"RELIANCE": 50000, "TCS": 30000}
    cfg       : stocks config (loaded from yaml if None)

    Returns
    -------
    dict with keys:
      total_notional_inr, positions_detail, sector_exposure,
      concentration_warnings, portfolio_metrics, beta_source, var_method_note
    """
    if cfg is None:
        cfg = load_stocks_config()

    output_dir = cfg["output_dir"]
    date_col = cfg.get("date_column", "date")

    symbols = list(positions.keys())
    total_notional = sum(positions.values())

    if total_notional <= 0:
        return {"error": "total_notional_zero_or_negative"}

    # Fetch real NIFTY50 index returns
    market_ret = _fetch_nifty_returns()
    beta_source = "NIFTY50 (^NSEI via yfinance, 60-day OLS)" if market_ret is not None \
        else "unavailable (^NSEI fetch failed — beta not computed)"

    # Load stock returns for all held symbols
    stock_returns: Dict[str, pd.Series] = {}
    for sym in symbols:
        ret = _load_returns(sym, output_dir, date_col)
        if ret is not None:
            stock_returns[sym] = ret

    # Per-position metrics
    positions_detail: List[Dict[str, Any]] = []
    warnings: List[str] = []
    betas: List[float] = []
    vols: List[float] = []
    weights: List[float] = []

    for sym, notional in positions.items():
        weight = notional / total_notional
        sector = SECTOR_MAP.get(sym, "Unknown")

        beta = float("nan")
        daily_vol = float("nan")

        if sym in stock_returns:
            ret = stock_returns[sym]
            if market_ret is not None:
                beta = _estimate_beta(ret, market_ret)
            daily_vol = _estimate_daily_vol(ret)

        positions_detail.append({
            "symbol": sym,
            "notional_inr": round(notional, 2),
            "weight_pct": round(weight * 100, 2),
            "sector": sector,
            "beta": round(beta, 3) if not math.isnan(beta) else None,
            "daily_vol_pct": round(daily_vol * 100, 3) if not math.isnan(daily_vol) else None,
            "usdinr_sensitivity": _usdinr_sensitivity(sym),
            "oil_sensitivity": _oil_sensitivity(sym),
            "market_cap_tier": _market_cap_tier(sym, output_dir),
        })

        if not math.isnan(beta):
            betas.append(beta)
            weights.append(weight)
        if not math.isnan(daily_vol):
            vols.append(daily_vol)

        if weight > 0.10:
            warnings.append(
                f"HIGH_CONCENTRATION: {sym} is {weight*100:.1f}% of portfolio (>10%)"
            )

    # Classification coverage — how many holdings have a known sector
    n_total = len(positions_detail)
    n_classified = sum(1 for p in positions_detail if p["sector"] != "Unknown")
    n_mktcap_known = sum(1 for p in positions_detail if p["market_cap_tier"] != "unknown")
    coverage_pct = round(n_classified / n_total * 100, 1) if n_total else 0.0

    # Sector concentration
    sector_notional: Dict[str, float] = {}
    for entry in positions_detail:
        sec = entry["sector"]
        sector_notional[sec] = sector_notional.get(sec, 0) + entry["notional_inr"]

    sector_exposure = [
        {
            "sector": sec,
            "notional_inr": round(n, 2),
            "weight_pct": round((n / total_notional) * 100, 2),
        }
        for sec, n in sorted(sector_notional.items(), key=lambda x: -x[1])
    ]

    for entry in sector_exposure:
        # "Unknown" is a coverage state (out-of-NSE-500), not a concentration risk —
        # never surface it as a SECTOR_CONCENTRATION finding (BUG 1). The covered/
        # not-yet-covered framing owns that story instead.
        if entry["sector"] != "Unknown" and entry["weight_pct"] > 30:
            warnings.append(
                f"SECTOR_CONCENTRATION: {entry['sector']} is {entry['weight_pct']:.1f}% of portfolio (>30%)"
            )

    sorted_weights = sorted([e["weight_pct"] for e in positions_detail], reverse=True)
    top5_weight = sum(sorted_weights[:5])
    if top5_weight > 60 and len(positions) > 5:
        warnings.append(
            f"PORTFOLIO_CONCENTRATION: top-5 positions are {top5_weight:.1f}% of portfolio (>60%)"
        )

    # Diversification (Layer 1) — effective number of names via inverse HHI (1/Σwᵢ²).
    weight_fracs = [e["weight_pct"] / 100 for e in positions_detail]
    hhi = sum(w * w for w in weight_fracs)
    effective_n = round(1.0 / hhi, 2) if hhi > 0 else 0.0
    diversification = {
        "effective_n": effective_n,
        "n_positions": len(positions_detail),
        "top5_weight_pct": round(top5_weight, 1),
        "read": (
            f"{len(positions_detail)} names but {top5_weight:.1f}% in the top 5 — "
            f"effective diversification is ~{round(effective_n)} stock(s)."
        ),
    }

    # Risk contribution (Layer 1) — share of portfolio risk each position drives (wᵢ·σᵢ),
    # so the table can sort by risk driven, not just weight. Positions without vol get None
    # (listed separately in the UI as "risk not yet measurable").
    rc_raw = {
        p["symbol"]: (p["weight_pct"] / 100) * p["daily_vol_pct"]
        for p in positions_detail if p["daily_vol_pct"] is not None
    }
    rc_total = sum(rc_raw.values())
    for p in positions_detail:
        p["risk_contribution_pct"] = (
            round(rc_raw[p["symbol"]] / rc_total * 100, 1)
            if p["symbol"] in rc_raw and rc_total > 0 else None
        )

    # Portfolio-level metrics
    weighted_beta: Optional[float] = None
    if betas and weights:
        w_arr = np.array(weights) / np.sum(weights)   # renormalise to sum=1
        weighted_beta = float(np.dot(w_arr, np.array(betas)))

    portfolio_daily_vol: Optional[float] = None
    var_95_1day_inr: Optional[float] = None
    if vols:
        vol_arr = np.array(vols)
        w_for_vol = np.array([
            positions_detail[i]["weight_pct"] / 100
            for i in range(len(positions_detail))
            if positions_detail[i]["daily_vol_pct"] is not None
        ])
        if len(w_for_vol) == len(vol_arr):
            portfolio_daily_vol = float(np.sqrt(np.sum((w_for_vol * vol_arr) ** 2)))
            var_95_1day_inr = _Z_95 * portfolio_daily_vol * total_notional

    vol_cv: Optional[float] = None
    if len(vols) >= 3:
        vol_mean = np.mean(vols)
        if vol_mean > 0:
            vol_cv = float(np.std(vols, ddof=1) / vol_mean)

    # Risk coverage (B4) — portfolio beta/vol/VaR are computed only over positions
    # with sufficient price history. When that is a subset, the aggregate numbers can
    # look reassuringly small (e.g. a high-vol small-cap book reading near-zero), so
    # surface the coverage explicitly rather than presenting a partial figure as whole.
    n_with_vol = sum(1 for p in positions_detail if p["daily_vol_pct"] is not None)
    n_with_beta = sum(1 for p in positions_detail if p["beta"] is not None)
    vol_coverage_pct = round(n_with_vol / n_total * 100, 1) if n_total else 0.0
    beta_coverage_pct = round(n_with_beta / n_total * 100, 1) if n_total else 0.0
    risk_coverage_note: Optional[str] = None
    if n_total and (n_with_vol < n_total or n_with_beta < n_total):
        parts: List[str] = []
        if n_with_vol < n_total:
            parts.append(f"volatility for {n_with_vol} of {n_total}")
        if n_with_beta < n_total:
            parts.append(f"beta for {n_with_beta} of {n_total}")
        risk_coverage_note = (
            "Risk metrics cover " + " and ".join(parts) + " holdings. "
            "Positions with limited price history are excluded from portfolio "
            "beta / volatility / VaR — your actual risk may be higher."
        )

    portfolio_metrics: Dict[str, Any] = {
        "total_notional_inr": round(total_notional, 2),
        "n_positions": len(symbols),
        "n_sectors": len(sector_notional),
        "weighted_avg_beta": round(weighted_beta, 3) if weighted_beta is not None else None,
        "portfolio_daily_vol_pct": round(portfolio_daily_vol * 100, 3) if portfolio_daily_vol is not None else None,
        "var_95_1day_inr": round(var_95_1day_inr, 2) if var_95_1day_inr is not None else None,
        "vol_heterogeneity_cv": round(vol_cv, 3) if vol_cv is not None else None,
        "diversification": diversification,
        **_composition_mix(positions_detail, output_dir),
        "risk_coverage": {
            "n_total": n_total,
            "n_with_vol": n_with_vol,
            "n_with_beta": n_with_beta,
            "vol_coverage_pct": vol_coverage_pct,
            "beta_coverage_pct": beta_coverage_pct,
            "note": risk_coverage_note,
        },
        "classification_coverage": {
            "n_classified": n_classified,
            "n_unknown": n_total - n_classified,
            "coverage_pct": coverage_pct,
            "n_mktcap_known": n_mktcap_known,
            "note": (
                None if coverage_pct >= 80
                else f"Sector data available for {n_classified} of {n_total} holdings. "
                     "Sector analysis reflects classified holdings only."
            ),
        },
    }

    # Market-cap exposure
    mktcap_notional: Dict[str, float] = {}
    for entry in positions_detail:
        tier = entry["market_cap_tier"]
        mktcap_notional[tier] = mktcap_notional.get(tier, 0) + entry["notional_inr"]

    market_cap_exposure = [
        {
            "tier": tier,
            "notional_inr": round(n, 2),
            "weight_pct": round((n / total_notional) * 100, 2),
        }
        for tier, n in sorted(mktcap_notional.items(), key=lambda x: -x[1])
    ]

    # Universe coverage (PR-2) — out-of-NSE-500 holdings are "not yet covered", never
    # lumped into an "Unknown" data-quality slice. Layers read this to state scope up front.
    in_universe = [p["symbol"] for p in positions_detail if p["sector"] != "Unknown"]
    out_of_universe = [p["symbol"] for p in positions_detail if p["sector"] == "Unknown"]
    covered_notional = sum(
        p["notional_inr"] for p in positions_detail if p["sector"] != "Unknown"
    )
    coverage = {
        "in_universe_n": len(in_universe),
        "in_universe_symbols": in_universe,
        "out_of_universe_symbols": out_of_universe,
        "covered_weight_pct": round(covered_notional / total_notional * 100, 1) if total_notional else 0.0,
    }

    return {
        "total_notional_inr": round(total_notional, 2),
        "positions_detail": positions_detail,
        "sector_exposure": sector_exposure,
        "market_cap_exposure": market_cap_exposure,
        "concentration_warnings": warnings,
        "portfolio_metrics": portfolio_metrics,
        "coverage": coverage,
        "beta_source": beta_source,
        "var_method_note": (
            "VaR uses diagonal covariance (zero inter-stock correlation). "
            "Actual VaR is higher in correlated drawdowns."
        ),
    }


# ----------------------------------------------------------------
# Live-holdings convenience wrapper (P1.12)
# ----------------------------------------------------------------

def decompose_from_holdings(
    holdings: List[Dict[str, Any]],
    *,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Translate get_holdings_for_user() rows into the positions dict
    expected by decompose_portfolio() and run the decomposition.

    Each holding dict must contain: symbol, qty, ltp (last traded price).
    Falls back to avg_price when ltp is zero or absent.
    Returns {"status": "no_holdings"} when no valid positions are found.
    """
    positions: Dict[str, float] = {}
    # Track (notional, return_pct) per symbol for sector weighted-return calc.
    symbol_notional: Dict[str, float] = {}
    symbol_return_pct: Dict[str, Optional[float]] = {}

    for h in holdings:
        sym = h.get("symbol", "")
        if not sym:
            continue
        qty = float(h.get("qty", 0) or 0)
        ltp = float(h.get("ltp", 0) or 0)
        avg_price = float(h.get("avg_price", 0) or 0)
        price = ltp if ltp > 0 else avg_price
        if qty > 0 and price > 0:
            notional = qty * price
            positions[sym] = notional
            symbol_notional[sym] = notional
            if avg_price > 0 and ltp > 0:
                symbol_return_pct[sym] = (ltp - avg_price) / avg_price * 100
            else:
                symbol_return_pct[sym] = None

    if not positions:
        return {"status": "no_holdings", "reason": "No valid positions found."}

    result = decompose_portfolio(positions, cfg=cfg)

    # Annotate each sector_exposure entry with weighted_return_pct.
    for entry in result.get("sector_exposure", []):
        sector = entry["sector"]
        sector_total = 0.0
        weighted_sum = 0.0
        has_any = False
        for sym, notional in symbol_notional.items():
            if SECTOR_MAP.get(sym, "Unknown") != sector:
                continue
            ret = symbol_return_pct.get(sym)
            if ret is not None:
                weighted_sum += ret * notional
                sector_total += notional
                has_any = True
        entry["weighted_return_pct"] = round(weighted_sum / sector_total, 2) if has_any and sector_total > 0 else None

    return result
