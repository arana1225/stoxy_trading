"""
Stoxy Daily Symbol Digest
--------------------------
Aggregates the information layer for a single NSE symbol into a structured
snapshot that the API and the LLM summary layer can consume.

No ML inference is done here — only data aggregation from existing
feature parquet and registry outputs.

Output shape:
{
  "symbol": "RELIANCE",
  "as_of_date": "2026-05-10",
  "price_action": {
    "close": 2847.0,
    "return_1d_pct": 1.82,
    "volume_vs_avg_ratio": 1.23,
    "regime": "TRENDING"
  },
  "sentiment": {
    "score": 0.35,
    "label": "positive",
    "news_count_7d": 12,
    "trend": "improving"   # "improving" | "deteriorating" | "stable" | "unavailable"
  },
  "fundamentals": {
    "pe_ratio": 24.1,
    "pb_ratio": 2.1,
    "roe": 0.14,
    "debt_equity": 0.45,
    "refresh_date": "2026-05-07"
  },
  "corporate_actions": [...],    # last 30 days
  "insider_activity": [...],     # last 30 days
  "ml_coverage": {               # honest coverage map
    "t+1": "NO_MODEL",
    "t+5": "NO_MODEL",
    ...
  },
  "plain_english_summary": "...",  # LLM-generated, or None if API unavailable
}
"""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from core.config import load_stocks_config
from core.sector_taxonomy import list_symbols_in_sector
from services.learning.model_registry import get_model_info
from stocks.models.predict_xgboost import detect_regime, detect_sector_regime

logger = logging.getLogger("stoxy.digest")

# Fundamentals refresh quarterly, so they naturally lag the daily price. Beyond
# this many days behind the latest price we flag the gap so a stale P/E is never
# shown beside a current price without a note (X15). Override: STOXY_FUND_STALE_DAYS.
_FUND_STALE_DAYS = int(os.getenv("STOXY_FUND_STALE_DAYS", "45"))

# Plausibility band for a DERIVED P/E (close / fund_eps). fund_eps is not
# unit-consistent across the feature universe, so a derived multiple outside this
# band signals bad input units rather than an exotic valuation — it is suppressed
# instead of published. Real NSE large-caps sit well inside 1x-250x.
_DERIVED_PE_MIN = float(os.getenv("STOXY_DERIVED_PE_MIN", "1"))
_DERIVED_PE_MAX = float(os.getenv("STOXY_DERIVED_PE_MAX", "250"))

# Equity dividend yields above this are data errors (unadjusted price, bad source
# units, special-dividend artefact) — suppress rather than serve (Y10: BAJFINANCE
# showed 56%, real ~0.56%). Override: STOXY_MAX_DIVIDEND_YIELD_PCT.
_MAX_DIVIDEND_YIELD_PCT = float(os.getenv("STOXY_MAX_DIVIDEND_YIELD_PCT", "15"))


def _clamp_dividend_yield_pct(yield_pct: Optional[float]) -> Optional[float]:
    """Single guard for any dividend-yield-in-percent before it is surfaced.

    Returns a rounded percent, or None when the value is missing, non-finite,
    negative, or implausibly high (>_MAX_DIVIDEND_YIELD_PCT). Every surfacing path
    routes through this so the 0.56→56% unit bug can't be reintroduced by a new
    code path. NOTE: this catches a GROSS unit error (a fraction mistaken for a
    percent lands >15% only when large); it does not, and cannot, repair a small
    fractional value — so always COMPUTE yield as rupees/price (unit-safe) rather
    than trusting a provider's `dividendYield` field.
    """
    if yield_pct is None:
        return None
    try:
        y = float(yield_pct)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(y) or y < 0:
        return None
    if y > _MAX_DIVIDEND_YIELD_PCT:
        logger.warning(
            "dividend yield %.2f%% implausible (>%.0f%%) — suppressing",
            y, _MAX_DIVIDEND_YIELD_PCT,
        )
        return None
    return round(y, 2)


def _dividend_yield_from_rupees(
    annual_rupees: Optional[float], price: Optional[float]
) -> Optional[float]:
    """Unit-safe dividend yield (%) = annual rupees / price, clamped. The ONLY
    correct way to derive yield — never from a provider `dividendYield` field
    (whose units are inconsistent: 0.56 means 0.56%, not a fraction)."""
    if annual_rupees is None or not price or price <= 0:
        return None
    try:
        return _clamp_dividend_yield_pct(float(annual_rupees) / float(price) * 100)
    except (TypeError, ValueError, ZeroDivisionError):
        return None

_SENTIMENT_TREND_WINDOW = 7   # days to compare for trend direction
_LOOKBACK_DAYS = 30
_NEWS_LOOKBACK_HOURS = 14 * 24  # 14 days
_NEWS_CAP = 5


def _safe(val, default=None):
    if val is None:
        return default
    try:
        f = float(val)
        return default if not np.isfinite(f) else round(f, 4)
    except (TypeError, ValueError):
        return default


def _load_features(symbol: str, cfg: dict) -> Optional[pd.DataFrame]:
    features_dir = os.path.join(cfg["output_dir"], "features")
    candidates = [
        os.path.join(features_dir, f"{symbol}_with_sentiment.parquet"),
        os.path.join(features_dir, f"{symbol}_features.parquet"),
    ]
    path = next((p for p in candidates if os.path.exists(p)), None)
    if path is None:
        logger.warning("No features found for %s", symbol)
        return None
    # Retry once on a transient read error (e.g. parquet mid-write during the
    # daily refresh). A covered symbol whose file exists must NOT silently fall
    # through to the flaky yfinance lite path just because one read blipped.
    last_exc: Optional[Exception] = None
    for attempt in range(2):
        try:
            df = pd.read_parquet(path)
            df[cfg["date_column"]] = pd.to_datetime(df[cfg["date_column"]], errors="coerce")
            df = df.sort_values(cfg["date_column"]).reset_index(drop=True)
            return df
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning("read_parquet failed for %s (attempt %d/2): %s", symbol, attempt + 1, exc)
    logger.error("Could not read features parquet for %s after retry: %s", symbol, last_exc)
    return None


@lru_cache(maxsize=1)
def _universe_latest() -> pd.DataFrame:
    """Latest row per symbol across all features parquets. Used for cross-sectional percentiles."""
    try:
        cfg = load_stocks_config()
        features_dir = Path(cfg["output_dir"]) / "features"
    except Exception:
        return pd.DataFrame()
    if not features_dir.exists():
        return pd.DataFrame()
    rows = []
    for fpath in sorted(features_dir.glob("*_features.parquet")):
        try:
            df = pd.read_parquet(fpath)
            if df.empty:
                continue
            last = df.iloc[-1].copy()
            last["__symbol"] = fpath.stem.replace("_features", "")
            rows.append(last)
        except Exception:
            continue
    return pd.DataFrame(rows) if rows else pd.DataFrame()


def _pct_score(value: Any, series: pd.Series, inverted: bool = False) -> Optional[int]:
    """0-10 percentile score of `value` within `series`.

    Returns None when value is null, series has too few points, or series has zero variance.
    `inverted=True` flips the ranking (lower value = higher score) — used for valuation/risk metrics.
    """
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return None
    s = pd.to_numeric(series, errors="coerce").dropna()
    if len(s) < 5 or s.std() < 1e-12:
        return None
    pct = float((s >= value).mean()) if inverted else float((s <= value).mean())
    return int(round(pct * 10))


def _quartiles(series: pd.Series) -> Optional[Dict[str, float]]:
    """Return p10/p25/p50/p75/p90 of a series, or None if too sparse."""
    s = pd.to_numeric(series, errors="coerce").dropna()
    if len(s) < 5 or s.std() < 1e-12:
        return None
    return {
        "p10": round(float(s.quantile(0.10)), 4),
        "p25": round(float(s.quantile(0.25)), 4),
        "p50": round(float(s.quantile(0.50)), 4),
        "p75": round(float(s.quantile(0.75)), 4),
        "p90": round(float(s.quantile(0.90)), 4),
    }


def _factor_anchor(
    score: Optional[int],
    value: Optional[float],
    series: pd.Series,
    label: str,
    unit: str,
    narrative: Optional[str] = None,
    inverted: bool = False,
) -> Dict[str, Any]:
    """Bundle a factor score with its raw value, universe quartiles, and a narrative line."""
    if score is None:
        return {"score": None, "value": None, "label": label, "unit": unit, "range": None, "narrative": None}
    return {
        "score": score,
        "value": round(float(value), 4) if value is not None and not pd.isna(value) else None,
        "label": label,
        "unit": unit,
        "range": _quartiles(series),
        "narrative": narrative,
        "inverted": inverted,
    }


def _narrative_for_score(
    label: str, score: Optional[int], context: str = "the universe", inverted: bool = False
) -> str:
    """Map a 0-10 score to a single descriptive sentence.

    inverted=True: high score = low raw value (e.g. P/E — score 8 means the stock's P/E
    is lower than 80% of peers). Narrates in raw-value terms so the LLM cannot confuse
    score direction with value direction.
    """
    if score is None:
        return f"{label} not available for this symbol."
    if inverted:
        # Express the raw value direction, not the score direction.
        # context may start with "the" (e.g. "the NIFTY universe") — don't add another "the".
        if score >= 8:
            return f"{label} is in the bottom 20% of {context} (lower than most peers)."
        if score >= 6:
            return f"{label} is below {context} median."
        if score == 5:
            return f"{label} is around {context} median."
        if score >= 3:
            return f"{label} is above {context} median."
        return f"{label} is in the top 20% of {context} (higher than most peers)."
    if score >= 8:
        return f"{label} ranks in the top 20% of {context}."
    if score >= 6:
        return f"{label} ranks above {context} median."
    if score == 5:
        return f"{label} sits around {context} median."
    if score >= 3:
        return f"{label} ranks below {context} median."
    return f"{label} ranks in the bottom 20% of {context}."


def _technical_indicators(df: pd.DataFrame) -> Dict[str, Any]:
    """Five neutral 0-10 factor scores for SignalBars, each with universe quartiles
    and a one-line narrative so the frontend can render a BulletChart with context.

    Dimensions: momentum, valuation, quality, sentiment, insider_score.
    Each anchor contains: score (0-10), raw value, label, unit, range (p10/p25/p50/p75/p90),
    narrative. Score is None when input has zero variance or is unavailable; UI
    filters those out.
    """
    if df is None or df.empty:
        return {}
    row = df.iloc[-1]
    universe = _universe_latest()

    # ---- Momentum: 21-day return vs OWN history (time-series factor) ----
    momentum_score, momentum_val = None, None
    momentum_series = pd.Series(dtype=float)
    if "return_21d" in df.columns:
        momentum_series = df["return_21d"]
        momentum_val = row.get("return_21d")
        momentum_score = _pct_score(momentum_val, momentum_series)
    # B2: emit value + quartiles in percent units. unit "pct" means "already a
    # percentage" across every anchor (matching the ROE anchor and BoxAndTick), so
    # the frontend renders all pct dimensions identically. return_21d is a fraction,
    # so scale it ×100 here. (Score is a rank percentile — scale-invariant — so it
    # is computed above on the raw fraction and is unaffected.)
    momentum_anchor = _factor_anchor(
        score=momentum_score,
        value=(momentum_val * 100) if momentum_val is not None and not pd.isna(momentum_val) else momentum_val,
        series=momentum_series * 100,
        label="Momentum (21d return)",
        unit="pct",
        narrative=_narrative_for_score("21-day return", momentum_score, "the stock's own history"),
    )

    # ---- Valuation: P/E vs UNIVERSE, inverted (lower = better value) ----
    val_score, val_value = None, None
    val_series = pd.Series(dtype=float)
    pe_col = next((c for c in ("scrn_pe", "pe_ratio") if c in df.columns), None)
    if pe_col and not universe.empty and pe_col in universe.columns:
        val_value = row.get(pe_col)
        val_series = pd.to_numeric(universe[pe_col], errors="coerce").where(lambda s: s > 0).dropna()
        if val_value and val_value > 0:
            val_score = _pct_score(val_value, val_series, inverted=True)
    val_anchor = _factor_anchor(
        score=val_score,
        value=val_value,
        series=val_series,
        label="Valuation (P/E)",
        unit="ratio",
        narrative=_narrative_for_score("P/E", val_score, "the NIFTY universe", inverted=True),
        inverted=True,
    )

    # ---- Quality: ROE vs UNIVERSE ----
    q_score, q_value = None, None
    q_series = pd.Series(dtype=float)
    roe_col = next((c for c in ("scrn_roe",) if c in df.columns), None)
    if roe_col and not universe.empty and roe_col in universe.columns:
        q_value = row.get(roe_col)
        q_series = pd.to_numeric(universe[roe_col], errors="coerce").dropna()
        q_score = _pct_score(q_value, q_series)
    q_anchor = _factor_anchor(
        score=q_score,
        value=q_value,
        series=q_series,
        label="Quality (ROE)",
        unit="pct",
        narrative=_narrative_for_score("ROE", q_score, "the NIFTY universe"),
    )

    # ---- Sentiment: news sentiment vs UNIVERSE ----
    s_score, s_value = None, None
    s_series = pd.Series(dtype=float)
    sent_col = next(
        (c for c in ("news_sentiment_rolling_mean", "news_sentiment_score") if c in df.columns),
        None,
    )
    if sent_col and not universe.empty and sent_col in universe.columns:
        s_value = row.get(sent_col)
        s_series = pd.to_numeric(universe[sent_col], errors="coerce").dropna()
        s_score = _pct_score(s_value, s_series)
    s_anchor = _factor_anchor(
        score=s_score,
        value=s_value,
        series=s_series,
        label="News sentiment",
        unit="score",
        narrative=_narrative_for_score("News sentiment", s_score, "the universe"),
    )

    # ---- Insider activity: aggregate recent net-shares ----
    insider_score = None
    insider_narrative = "No insider activity in the past 90 days."
    if "insider_net_shares" in df.columns:
        date_col = "date" if "date" in df.columns else None
        if date_col:
            cutoff = df[date_col].max() - pd.Timedelta(days=90)
            recent = df[df[date_col] >= cutoff]
        else:
            recent = df.tail(63)
        nonzero = recent["insider_net_shares"].where(recent["insider_net_shares"] != 0).dropna()
        if not nonzero.empty:
            net_total = float(nonzero.sum())
            if net_total > 0:
                insider_score = 8
                insider_narrative = f"Net insider buying of {int(net_total):,} shares in the past 90 days."
            elif net_total < 0:
                insider_score = 3
                insider_narrative = f"Net insider selling of {int(abs(net_total)):,} shares in the past 90 days."
            else:
                insider_score = 5
                insider_narrative = "Insider trades balanced in the past 90 days."
    insider_anchor = {
        "score": insider_score,
        "value": None,
        "label": "Insider activity",
        "unit": "score",
        "range": None,
        "narrative": insider_narrative,
        "inverted": False,
    }

    # ---- RSI-14 — present in parquet for all covered symbols ----
    rsi_14 = None
    if "rsi" in df.columns:
        rsi_raw = _safe(row.get("rsi"))
        if rsi_raw is not None:
            rsi_14 = round(rsi_raw, 1)

    return {
        # Back-compat: scalar scores (frontend old reader still works)
        "momentum_score": momentum_anchor["score"],
        "valuation_score": val_anchor["score"],
        "quality_score": q_anchor["score"],
        "sentiment_score": s_anchor["score"],
        "insider_score": insider_anchor["score"],
        "rsi_14": rsi_14,
        # New: full anchors for BulletChart visual
        "factor_anchors": {
            "momentum": momentum_anchor,
            "valuation": val_anchor,
            "quality": q_anchor,
            "sentiment": s_anchor,
            "insider": insider_anchor,
        },
    }


def _series(df: pd.DataFrame, symbol: str, cfg: dict) -> Dict[str, Any]:
    """Historical chart series for visuals.

    Returns:
      price_1y: [{date, close}] — last 252 trading days for price sparkline
      sector_proxy_63d: [{date, stock_norm, sector_norm}] — last 63 days normalized to 100
                        at start. Sector proxy = mean of peer stocks' normalized closes.

    Each series is downsampled to ~120 points max to keep payload small.
    """
    date_col = cfg["date_column"]
    price_col = cfg["price_column"]

    # Price 1Y series for PriceSparkline
    price_1y: List[Dict[str, Any]] = []
    if price_col in df.columns:
        tail = df[[date_col, price_col]].dropna().tail(252)
        # Downsample to ~120 points
        step = max(1, len(tail) // 120)
        for _, r in tail.iloc[::step].iterrows():
            price_1y.append({
                "date": str(r[date_col])[:10],
                "close": round(float(r[price_col]), 2),
            })

    # 63-day sector comparison (stock vs sector proxy = avg of normalized peer closes)
    sector_proxy: List[Dict[str, Any]] = []
    try:
        sector = str(df.iloc[-1].get("sector") or "")
        peers = [p for p in list_symbols_in_sector(sector) if p != symbol] if sector else []
        if price_col in df.columns and peers:
            features_dir = Path(cfg["output_dir"]) / "features"
            stock_window = df[[date_col, price_col]].dropna().tail(63).reset_index(drop=True)
            if len(stock_window) >= 30:
                # Normalize stock to 100 at start
                stock_base = float(stock_window[price_col].iloc[0])
                stock_norm = (stock_window[price_col] / stock_base * 100).round(2)

                # Load peer windows aligned to stock dates
                peer_norms = []
                for peer in peers[:10]:  # cap peer count for speed
                    peer_path = features_dir / f"{peer}_features.parquet"
                    if not peer_path.exists():
                        continue
                    try:
                        peer_df = pd.read_parquet(peer_path, columns=[date_col, price_col])
                        peer_df[date_col] = pd.to_datetime(peer_df[date_col], errors="coerce")
                        peer_df = peer_df.dropna().sort_values(date_col).reset_index(drop=True)
                        # Align by date
                        merged = pd.merge(
                            stock_window[[date_col]],
                            peer_df,
                            on=date_col,
                            how="left",
                        )
                        peer_close = pd.to_numeric(merged[price_col], errors="coerce")
                        if peer_close.notna().sum() < 20:
                            continue
                        base = float(peer_close.dropna().iloc[0])
                        if base <= 0:
                            continue
                        peer_norms.append(peer_close / base * 100)
                    except Exception:
                        continue

                if peer_norms:
                    peer_avg = pd.concat(peer_norms, axis=1).mean(axis=1).round(2)
                    for i, r in stock_window.iterrows():
                        sector_proxy.append({
                            "date": str(r[date_col])[:10],
                            "stock": float(stock_norm.iloc[i]),
                            "sector": float(peer_avg.iloc[i]) if pd.notna(peer_avg.iloc[i]) else None,
                        })
    except Exception as exc:
        logger.debug("sector_proxy series failed for %s: %s", symbol, exc)

    return {
        "price_1y": price_1y,
        "sector_comparison_63d": sector_proxy,
    }


def _fundamental_anchors(df: pd.DataFrame) -> Dict[str, Any]:
    """Cross-sectional context for fundamentals: universe median per metric.

    Lets the frontend show "P/E 22.8 vs NIFTY median 20.5" inline.
    """
    universe = _universe_latest()
    if universe.empty:
        return {}

    def _median(col: str) -> Optional[float]:
        if col not in universe.columns:
            return None
        s = pd.to_numeric(universe[col], errors="coerce").where(lambda x: x > 0).dropna()
        if len(s) < 5:
            return None
        return round(float(s.median()), 2)

    return {
        "pe_median": _median("scrn_pe"),
        "pb_median": _median("scrn_pb"),
        "roe_median": _median("scrn_roe"),
        "debt_equity_median": _median("fund_debt_to_equity"),
    }


# Bank-specific ratio columns (B05) → digest block keys. Present only for lenders.
# Each carries a plausibility band so a mis-parsed/garbage value is dropped rather
# than served (the honesty USP). Gross/Net NPA come from Screener's standalone page;
# NIM/CAR/CASA are not available from Screener but are kept for a future source.
_BANK_METRIC_COLS = {
    "nim": ("scrn_nim", 0.0, 15.0),
    "gross_npa": ("scrn_gross_npa", 0.0, 30.0),
    "net_npa": ("scrn_net_npa", 0.0, 30.0),
    "car": ("scrn_car", 5.0, 35.0),
    "casa": ("scrn_casa", 0.0, 100.0),
}


def _bank_metrics(df: pd.DataFrame) -> Dict[str, Any]:
    """Bank-specific ratios from the feature parquet, or {} for non-lenders (B05).

    Surfaces NIM / Gross NPA / Net NPA / CAR / CASA when the Screener bank scrape
    has populated them; returns {} when no bank column is present or non-null, so a
    non-bank never carries an empty bank block. Each value is plausibility-banded so
    a stray mis-parsed value is dropped rather than served.
    """
    if df is None or df.empty:
        return {}
    row = df.iloc[-1]
    out: Dict[str, Any] = {}
    for key, (col, lo, hi) in _BANK_METRIC_COLS.items():
        if col not in df.columns:
            continue
        val = _safe(row.get(col))
        if val is None or not (lo <= val <= hi):
            continue
        out[key] = round(val, 2)
    return out


def _sector_fundamental_medians(symbol: str, df: pd.DataFrame, cfg: dict) -> Dict[str, Any]:
    """Median P/E and ROE across the stock's SECTOR peers (B03).

    Corrects the benchmark: valuation should be read against sector peers, not the
    whole NIFTY universe ("TCS P/E vs its sector?"). Reuses the sector taxonomy +
    per-symbol parquets (same source as _sector_context), so the figure is grounded
    in real peer data — never an invented "sector average". Includes the stock
    itself in the median (it is part of its sector). Degrades to None medians when
    the sector is Unknown or too few peers have data.
    """
    row = df.iloc[-1]
    sector = str(row.get("sector") or "Unknown")
    result: Dict[str, Any] = {
        "sector": sector,
        "sector_pe_median": None,
        "sector_roe_median": None,
        "sector_peer_count": 0,
    }
    if sector == "Unknown":
        return result

    members = list_symbols_in_sector(sector)
    if not members:
        return result

    features_dir = os.path.join(cfg["output_dir"], "features")
    pes: List[float] = []
    roes: List[float] = []
    counted = 0
    for sym in members:
        fpath = os.path.join(features_dir, f"{sym}_features.parquet")
        if not os.path.isfile(fpath):
            continue
        try:
            # Close + fund_eps back the derived-P/E fallback below. Read them
            # defensively: older parquets may predate some of these columns.
            # Case-insensitive: cfg["price_column"] is "close" but the parquets
            # carry the yfinance-cased "Close".
            wanted = {"scrn_pe", "scrn_roe", "fund_metric_pe_ttm", "fund_eps",
                      "fund_return_on_equity", str(cfg["price_column"]).lower()}
            peer = pd.read_parquet(fpath)
            keep = [c for c in peer.columns if c.lower() in wanted]
            if not keep:
                continue
            peer = peer[keep]
            peer.columns = [c.lower() for c in peer.columns]
            if peer.empty:
                continue
            last = peer.iloc[-1]
        except Exception:
            continue
        counted += 1
        pe = _safe(last.get("scrn_pe"))
        if pe is None or pe <= 0:
            # The direct P/E columns come from the Screener.in scrape, which
            # throttles — in practice they go entirely NaN across the universe
            # while Close and fund_eps stay fresh, silently killing the sector
            # benchmark. Fall back to the reported TTM P/E, then to Close/EPS, so
            # the figure degrades to a computed value instead of to nothing.
            pe = _safe(last.get("fund_metric_pe_ttm"))
        if pe is None or pe <= 0:
            close = _safe(last.get(str(cfg["price_column"]).lower()))
            eps = _safe(last.get("fund_eps"))
            if close is not None and eps is not None and eps > 0:
                pe = round(close / eps, 4)
        if pe is not None and pe > 0:
            pes.append(pe)
        roe = _safe(last.get("scrn_roe"))
        if roe is None:
            # Same Screener-throttle problem as P/E above. fund_return_on_equity
            # is a fraction (0.459); scrn_roe is a percentage (45.9) — convert so
            # the two sources never mix units inside one median.
            roe_frac = _safe(last.get("fund_return_on_equity"))
            if roe_frac is not None:
                roe = round(roe_frac * 100.0, 4)
        if roe is not None:
            roes.append(roe)

    # Need at least two peers for a meaningful median; one is just the stock itself.
    if len(pes) >= 2:
        result["sector_pe_median"] = round(float(np.median(pes)), 2)
    if len(roes) >= 2:
        result["sector_roe_median"] = round(float(np.median(roes)), 2)
    result["sector_peer_count"] = counted
    return result


def _price_action(df: pd.DataFrame, cfg: dict) -> dict:
    date_col = cfg["date_column"]
    price_col = cfg["price_column"]

    row = df.iloc[-1]
    close = _safe(row.get(price_col), 0.0)

    # 1-day return
    return_1d = None
    if len(df) >= 2:
        prev_close = _safe(df.iloc[-2].get(price_col), None)
        if prev_close and prev_close != 0:
            return_1d = round((close - prev_close) / prev_close * 100, 2)

    # Volume vs 20-day average
    vol_ratio = None
    if "volume" in df.columns and len(df) >= 20:
        avg_vol = df["volume"].iloc[-21:-1].mean()
        cur_vol = _safe(row.get("volume"), None)
        if avg_vol and avg_vol > 0 and cur_vol:
            vol_ratio = round(cur_vol / avg_vol, 2)

    # 52-week hi/lo (~252 trading days)
    fifty_two_high = None
    fifty_two_low = None
    if len(df) >= 2 and price_col in df.columns:
        window = df[price_col].iloc[-252:]
        valid = window.dropna()
        if len(valid) > 0:
            fifty_two_high = round(float(valid.max()), 2)
            fifty_two_low = round(float(valid.min()), 2)

    regime = detect_regime(df)
    as_of = str(row[date_col].date()) if pd.notna(row[date_col]) else None

    return {
        "close": close,
        "as_of_date": as_of,
        "return_1d_pct": return_1d,
        "volume_vs_avg_ratio": vol_ratio,
        "fifty_two_week_high": fifty_two_high,
        "fifty_two_week_low": fifty_two_low,
        "regime": regime,
    }


def _sentiment(df: pd.DataFrame) -> dict:
    sentiment_col = next((c for c in df.columns if "sentiment_score" in c), None)
    label_col = next((c for c in df.columns if "sentiment_label" in c), None)
    news_col = next((c for c in df.columns if "news_count" in c), None)

    if sentiment_col is None:
        return {"score": None, "label": None, "news_count_7d": None, "trend": "unavailable"}

    score = _safe(df.iloc[-1].get(sentiment_col))
    label = str(df.iloc[-1].get(label_col, "")) if label_col else None
    news_count = _safe(df.iloc[-1].get(news_col)) if news_col else None

    trend = "stable"
    if len(df) >= _SENTIMENT_TREND_WINDOW + 1:
        recent_avg = df[sentiment_col].iloc[-_SENTIMENT_TREND_WINDOW:].mean()
        prior_avg = df[sentiment_col].iloc[-_SENTIMENT_TREND_WINDOW * 2:-_SENTIMENT_TREND_WINDOW].mean()
        if np.isfinite(recent_avg) and np.isfinite(prior_avg):
            delta = recent_avg - prior_avg
            if delta > 0.05:
                trend = "improving"
            elif delta < -0.05:
                trend = "deteriorating"

    return {
        "score": score,
        "label": label,
        "news_count_7d": int(news_count) if news_count is not None else None,
        "trend": trend,
    }


def _fundamentals(df: pd.DataFrame) -> dict:
    field_map = {
        "pe_ratio": ["scrn_pe", "fund_metric_pe_ttm", "pe_ratio", "pe", "P/E"],
        "pb_ratio": ["scrn_pb", "fund_metric_pb_annual", "pb_ratio", "pb", "P/B"],
        # fund_return_on_equity is a FRACTION (0.459) while every other candidate
        # here is already a percentage — normalised below, not in this map.
        "roe": ["scrn_roe", "roe", "return_on_equity", "fund_return_on_equity"],
        "debt_equity": ["fund_debt_to_equity", "debt_to_equity", "debt_equity", "debtToEquity"],
        "dividend_yield": [
            "fund_metric_dividend_yield_indicated",  # actual feature column name
            "metric_dividend_yield_indicated",
            "fund_dividend_yield",
            "scrn_dividend_yield",
            "dividend_yield",
            "dividendYield",
        ],
    }
    row = df.iloc[-1]
    result: Dict[str, Any] = {}
    for key, candidates in field_map.items():
        val = None
        for c in candidates:
            # Keep scanning past a column that exists but is empty. The Screener.in
            # scrape throttles and leaves its columns (scrn_pe, scrn_roe) present
            # but all-NaN; breaking on mere existence let that mask every later
            # fallback, so the metric silently disappeared from digests and the
            # comparison panel instead of degrading to the next source.
            if c in df.columns:
                candidate = _safe(row.get(c))
                if candidate is not None:
                    # fund_return_on_equity stores a fraction; the ROE field is a
                    # percentage everywhere it is consumed (digest, comparison
                    # panel). Convert at the boundary so units never mix.
                    if c == "fund_return_on_equity":
                        candidate = round(candidate * 100.0, 4)
                    val = candidate
                    break
        # Defensive: a feature column carrying a percent must still pass the band
        # guard so a future/mis-unit'd column can't surface a 56%-style value.
        if key == "dividend_yield":
            val = _clamp_dividend_yield_pct(val)
        result[key] = val

    # Derived P/E: every direct source (scrn_pe, fund_metric_pe_ttm) is populated by
    # the Screener.in scrape and is in practice 100% NaN across the universe, while
    # close and fund_eps stay fresh. Compute price/EPS so valuation degrades to a
    # real figure instead of disappearing. Guarded on EPS > 0 — a loss-making
    # company has no meaningful P/E, and a negative one would read as "cheap".
    if result.get("pe_ratio") is None:
        price_col = next((c for c in ("close", "Close") if c in df.columns), None)
        close_val = _safe(row.get(price_col)) if price_col else None
        eps_val = _safe(row.get("fund_eps")) if "fund_eps" in df.columns else None
        if close_val is not None and eps_val is not None and eps_val > 0:
            derived = close_val / eps_val
            # fund_eps is NOT unit-consistent across the universe: TCS/HDFCBANK
            # carry an annual per-share figure (29-136) while INFY carries
            # 0.18-0.77, which derives ~4632x for a stock trading near 24x. A
            # confidently wrong valuation is worse than a missing one, so only a
            # plausible multiple is published; anything out of band stays None and
            # the metric is simply absent.
            if _DERIVED_PE_MIN <= derived <= _DERIVED_PE_MAX:
                result["pe_ratio"] = round(derived, 2)
            else:
                logger.debug(
                    "derived P/E %.2f out of band for close=%.2f eps=%.4f — suppressed",
                    derived, close_val, eps_val,
                )

    # Freshness: fundamentals lag the daily price (quarterly refresh). Carry an
    # as_of anchored to THIS row's price date (not datetime.now(), which drifts),
    # and flag when the gap vs the price is material so it's never shown silently.
    result["as_of"] = None
    result["refresh_date"] = None       # backward-compat alias (frontend reads this)
    result["age_days"] = None
    result["is_stale_vs_price"] = False

    date_col = next((c for c in ("date", "Date") if c in df.columns), None)
    price_date = pd.to_datetime(row.get(date_col), errors="coerce") if date_col else None
    anchor = price_date if (price_date is not None and not pd.isna(price_date)) \
        else pd.Timestamp(datetime.now())

    age_col = next((c for c in df.columns if "fundamentals_age" in c.lower()), None)
    age_days = _safe(row.get(age_col)) if age_col else None
    if age_days is not None:
        as_of = (anchor - timedelta(days=float(age_days))).strftime("%Y-%m-%d")
        age_int = int(round(float(age_days)))
        result["as_of"] = as_of
        result["refresh_date"] = as_of
        result["age_days"] = age_int
        if float(age_days) >= _FUND_STALE_DAYS:
            result["is_stale_vs_price"] = True
            result["staleness_note"] = (
                f"Fundamentals last updated {as_of} "
                f"(~{age_int} days before the latest price)."
            )

    return result


@lru_cache(maxsize=512)
def _dividends_cached(symbol: str, day: str) -> dict:
    """Raw dividend data from yfinance, cached per (symbol, day) — the ONLY network
    part. Keyed by (symbol, day) only (no price), so a startup warm and the live
    digest call share one cache entry. Returns {} when no dividend data exists.

    `day` scopes the cache to a trading day; never read it as the data's as_of.

    Coverage note: the corporate-actions ingestion currently writes empty raw
    dividend files, so the feature parquets carry no dividend events/yield. Until
    that pipeline gap is fixed, this read-time fallback surfaces the data directly.
    """
    try:
        import yfinance as yf
        tk = yf.Ticker(f"{symbol}.NS")
        ser = tk.dividends
        info = tk.info or {}
    except Exception as exc:  # noqa: BLE001
        logger.debug("dividend fetch failed for %s: %s", symbol, exc)
        return {}

    history: list[dict] = []
    ttm = 0.0
    try:
        if ser is not None and len(ser):
            cutoff = pd.Timestamp.now(tz=ser.index.tz) - pd.Timedelta(days=365)
            for dt, amt in ser.items():
                amt_f = float(amt)
                history.append({"date": str(dt)[:10], "amount": round(amt_f, 4)})
                if dt >= cutoff:
                    ttm += amt_f
            history = history[-12:][::-1]  # last 12 payouts, newest first
    except Exception as exc:  # noqa: BLE001
        logger.debug("dividend history parse failed for %s: %s", symbol, exc)

    ttm_amount = round(ttm, 2) if ttm > 0 else None
    # Rupee trailing-annual dividend: prefer yfinance's curated value (robust to the
    # TTM-window edge), fall back to our own trailing-12m sum.
    tar = info.get("trailingAnnualDividendRate")
    annual_rupees = float(tar) if isinstance(tar, (int, float)) and tar > 0 else (
        float(ttm_amount) if ttm_amount else None)

    if annual_rupees is None and not history:
        return {}
    return {
        "history": history,
        "ttm_amount": ttm_amount,
        "annual_rupees": annual_rupees,
        "info_price": info.get("currentPrice") or info.get("previousClose"),
    }


def _build_dividend_block(symbol: str, raw: dict, last_close: Optional[float], day: str) -> dict:
    """Compute the dividend yield from cached raw data + the digest's price. Cheap,
    no network — separated from the cached fetch so yield uses the live last_close
    without fragmenting the per-(symbol, day) network cache."""
    if not raw:
        return {}
    # Yield = annual dividend / price — unit-safe, clamped. NEVER trust yfinance's
    # `dividendYield` field (inconsistent units: 0.56 means 0.56%, not a fraction —
    # the old x100 heuristic produced 56%).
    annual_rupees = raw.get("annual_rupees")
    price = last_close or raw.get("info_price")
    yield_pct = _dividend_yield_from_rupees(annual_rupees, price)

    history = raw.get("history") or []
    if yield_pct is None and not history:
        return {}
    return {
        "yield_pct": yield_pct,
        "ttm_amount": raw.get("ttm_amount"),
        "history": history,
        "source": "yfinance",
        "as_of": day,
    }


# The dividend block is the ONLY network-dependent part of the digest. yfinance
# latency is intermittently terrible (12s+ hangs observed), and a synchronous call
# would block the whole digest — holding hostage the P/E etc. that already sit in
# the local parquet (Y07/Y04: "couldn't find the P/E"). We fetch it on a bounded
# background thread; if it exceeds the timeout we serve the digest WITHOUT the
# dividend block (degrade), and the abandoned thread still warms the per-day cache
# so the next call returns instantly. Override: STOXY_DIVIDEND_FETCH_TIMEOUT_S.
_DIVIDEND_FETCH_TIMEOUT_S = float(os.getenv("STOXY_DIVIDEND_FETCH_TIMEOUT_S", "4"))
# Hot-path budget for get_symbol_digest (the most-called chat tool). The on-disk
# digest build is <0.6s, so a bare 4s dividend wait was the ONLY thing that could
# push a cold digest past the chat turn budget (Q1: "couldn't find the P/E"). We
# wait at most this long for dividends in the digest path; on overrun we serve the
# digest WITHOUT the dividend block while the abandoned fetch keeps warming the
# per-day cache, so the next call returns instantly with dividends. Other callers
# (e.g. the screener) keep the full _DIVIDEND_FETCH_TIMEOUT_S. Override:
# STOXY_DIGEST_DIVIDEND_BUDGET_S.
_DIGEST_DIVIDEND_BUDGET_S = float(os.getenv("STOXY_DIGEST_DIVIDEND_BUDGET_S", "1.2"))
_DIVIDEND_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="div-fetch")


def warm_dividend_cache(symbols: list[str]) -> int:
    """Fire-and-forget prefetch of the per-(symbol, day) dividend cache.

    Submits each symbol's fetch to the bounded executor without waiting, so the
    first chat turn of the day finds the dividend block already cached instead of
    paying the cold yfinance latency. Safe to call at startup; never blocks.
    Returns the number of fetches submitted.
    """
    from datetime import date
    day = date.today().isoformat()
    seen: set[str] = set()
    n = 0
    for raw in symbols or []:
        sym = str(raw or "").upper().strip()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        try:
            _DIVIDEND_EXECUTOR.submit(_dividends_cached, sym, day)
            n += 1
        except Exception as exc:  # noqa: BLE001
            logger.debug("warm_dividend_cache submit failed for %s: %s", sym, exc)
    if n:
        logger.info("warm_dividend_cache: prefetching dividends for %d symbol(s)", n)
    return n


def _dividends(
    symbol: str,
    last_close: Optional[float] = None,
    *,
    max_wait: Optional[float] = None,
) -> dict:
    from concurrent.futures import TimeoutError as _FTimeout
    from datetime import date

    sym = symbol.upper()
    day = date.today().isoformat()
    # Hot-path callers (the digest) pass a tighter max_wait so a slow cold fetch
    # can never block past the chat budget; others get the full fetch timeout. A
    # already-cached (sym, day) entry returns instantly under either budget and
    # makes NO network call (the lru_cache short-circuits before yfinance).
    budget = _DIVIDEND_FETCH_TIMEOUT_S if max_wait is None else max_wait
    future = _DIVIDEND_EXECUTOR.submit(_dividends_cached, sym, day)
    try:
        raw = future.result(timeout=budget)
    except _FTimeout:
        # Abandon the wait (the thread keeps running and will warm the cache);
        # the digest proceeds with all its local data, just no dividend block.
        logger.warning(
            "dividend fetch for %s exceeded %ss — serving digest without dividends",
            sym, budget,
        )
        return {}
    except Exception as exc:  # noqa: BLE001
        logger.debug("dividend fetch failed for %s: %s", sym, exc)
        return {}
    return _build_dividend_block(sym, raw or {}, last_close, day)


def _corporate_actions(df: pd.DataFrame, cfg: dict) -> List[dict]:
    """Return recent corporate actions, filtered to real events and normalized.

    Output shape: [{date, action_type, description}, ...]. action_type ∈ {Dividend,
    Stock split, Buyback, Bonus}. Filtering uses *_event_flag columns, not raw values
    like split_ratio (which is 1 for every row by default).
    """
    date_col = cfg["date_column"]
    cutoff = df[date_col].max() - pd.Timedelta(days=_LOOKBACK_DAYS)
    recent = df[df[date_col] >= cutoff].copy()
    if recent.empty:
        return []

    events: List[dict] = []
    for _, row in recent.iterrows():
        date_str = str(row[date_col])[:10]

        # Dividend event
        div_flag = row.get("dividend_event_flag")
        if div_flag and float(div_flag) != 0:
            amount = row.get("dividend_amount")
            desc = (
                f"₹{float(amount):.2f} per share"
                if amount and not pd.isna(amount) and float(amount) != 0
                else None
            )
            events.append({"date": date_str, "action_type": "Dividend", "description": desc})

        # Stock split event — only when ratio differs from 1 (1 = "no split" baseline)
        split_flag = row.get("split_event_flag")
        if split_flag and float(split_flag) != 0:
            ratio = row.get("split_ratio")
            desc = (
                f"Ratio {float(ratio):g}"
                if ratio and not pd.isna(ratio) and float(ratio) != 1
                else None
            )
            events.append({"date": date_str, "action_type": "Stock split", "description": desc})

        # Buyback / bonus — only if explicit event flags exist
        buyback_flag = row.get("buyback_event_flag")
        if buyback_flag and float(buyback_flag) != 0:
            events.append({"date": date_str, "action_type": "Buyback", "description": None})
        bonus_flag = row.get("bonus_event_flag")
        if bonus_flag and float(bonus_flag) != 0:
            events.append({"date": date_str, "action_type": "Bonus", "description": None})

    return sorted(events, key=lambda e: e["date"], reverse=True)[:5]


def _insider_activity(df: pd.DataFrame, cfg: dict) -> List[dict]:
    """Return recent insider transactions with non-zero share count.

    Output shape: [{date, insider_net_shares, avg_insider_price}, ...]. Filters on
    insider_net_shares != 0 (not insider_feature_coverage, which is 1.0 everywhere).
    """
    if "insider_net_shares" not in df.columns:
        return []
    date_col = cfg["date_column"]
    cutoff = df[date_col].max() - pd.Timedelta(days=_LOOKBACK_DAYS)
    recent = df[
        (df[date_col] >= cutoff)
        & df["insider_net_shares"].notna()
        & (df["insider_net_shares"] != 0)
    ].copy()
    if recent.empty:
        return []

    events: List[dict] = []
    for _, row in recent.iterrows():
        net = row.get("insider_net_shares")
        if not net or pd.isna(net) or net == 0:
            continue
        avg_px = row.get("avg_insider_price")
        events.append({
            "date": str(row[date_col])[:10],
            "insider_net_shares": int(net),
            "avg_insider_price": (
                float(avg_px) if avg_px is not None and not pd.isna(avg_px) and float(avg_px) > 0 else None
            ),
        })
    return sorted(events, key=lambda e: e["date"], reverse=True)[:5]


def _sector_context(symbol: str, df: pd.DataFrame, cfg: dict) -> dict:
    """
    Build sector-relative context for the digest.

    Reads sector columns from the feature parquet (added by build_sector_features).
    Gracefully returns a minimal dict when sector features are absent.

    Fields:
      sector, sub_sector              — taxonomy labels
      sector_rank_3m_pct              — stock's within-sector 3m return percentile (0-100)
      sector_3m_return_pct            — sector index 3m return (%)
      sector_regime                   — HIGH_VOL_SECTOR | TRENDING_SECTOR | SIDEWAYS_SECTOR
      peer_count                      — number of mapped sector peers (excl. this symbol)
      outperforming_peers             — peers with higher sector_rank_3m (doing better)
      underperforming_peers           — peers with lower sector_rank_3m (doing worse)
    """
    row = df.iloc[-1]
    sector = str(row.get("sector") or "Unknown")
    sub_sector = str(row.get("sub_sector") or "")

    rank_3m = row.get("sector_rank_3m")
    rank_pct = round(float(rank_3m) * 100) if (rank_3m is not None and not pd.isna(rank_3m)) else None

    momentum = row.get("sector_momentum_3m")
    sector_3m_pct = (
        round(float(momentum) * 100, 2)
        if (momentum is not None and not pd.isna(momentum))
        else None
    )

    sector_regime = detect_sector_regime(df)

    # Peer comparison — only attempted when this symbol has a valid rank
    peers = [p for p in list_symbols_in_sector(sector) if p != symbol]
    peer_count = len(peers)
    outperforming: List[str] = []
    underperforming: List[str] = []

    if rank_3m is not None and not pd.isna(rank_3m):
        features_dir = os.path.join(cfg["output_dir"], "features")
        for peer in peers:
            peer_path = os.path.join(features_dir, f"{peer}_features.parquet")
            if not os.path.isfile(peer_path):
                continue
            try:
                peer_df = pd.read_parquet(peer_path, columns=["sector_rank_3m"])
                if peer_df.empty:
                    continue
                peer_rank = peer_df.iloc[-1].get("sector_rank_3m")
                if peer_rank is None or pd.isna(peer_rank):
                    continue
                if float(peer_rank) > float(rank_3m):
                    outperforming.append(peer)
                elif float(peer_rank) < float(rank_3m):
                    underperforming.append(peer)
            except Exception:
                continue

    # Three-layer 3m returns: stock, sector index, NIFTY 50
    def _three_month_return(series: Optional[Any]) -> Optional[float]:
        if series is None:
            return None
        try:
            import pandas as _pd
            s = series.dropna()
            if len(s) < 2:
                return None
            latest = float(s.iloc[-1])
            baseline_idx = max(0, len(s) - 64)
            baseline = float(s.iloc[baseline_idx])
            if baseline <= 0:
                return None
            return round((latest / baseline - 1.0) * 100.0, 2)
        except Exception:
            return None

    stock_3m: Optional[float] = None
    nifty_3m: Optional[float] = None
    try:
        from services.portfolio.price_loader import load_symbol_closes, load_nifty_closes
        stock_3m = _three_month_return(load_symbol_closes(symbol))
        nifty_3m = _three_month_return(load_nifty_closes())
    except Exception as exc:
        logger.debug("three-layer returns failed for %s: %s", symbol, exc)

    return {
        "sector": sector,
        "sub_sector": sub_sector,
        "sector_rank_3m_pct": rank_pct,
        "sector_3m_return_pct": sector_3m_pct,
        "stock_3m_return_pct": stock_3m,
        "nifty_3m_return_pct": nifty_3m,
        "sector_regime": sector_regime,
        "peer_count": peer_count,
        "outperforming_peers": outperforming,
        "underperforming_peers": underperforming,
    }


def _ml_coverage(symbol: str, horizons: list) -> dict:
    coverage = {}
    for h in horizons:
        info = get_model_info("xgb", symbol, h, mode="specialized")
        status = info.get("status", "unknown")
        effective = info.get("_effective_version")
        if effective is not None:
            coverage[f"t+{h}"] = "READY"
        elif status == "quarantined":
            coverage[f"t+{h}"] = "NO_MODEL"
        elif status == "candidate":
            coverage[f"t+{h}"] = "EXPERIMENTAL"
        else:
            coverage[f"t+{h}"] = "NO_MODEL"
    return coverage


def _build_summary_prompt(symbol: str, data: dict) -> str:
    pa = data.get("price_action", {})
    fund = data.get("fundamentals", {})
    fund_anchors = data.get("fundamental_anchors", {}) or {}
    sc = data.get("sector_context", {})
    ti = data.get("technical_indicators", {}) or {}
    anchors = ti.get("factor_anchors", {}) or {}

    lines = [f"Symbol: {symbol}, as of {pa.get('as_of_date')}"]
    lines.append(
        f"Close ₹{pa.get('close')} | 1d {pa.get('return_1d_pct')}% | "
        f"52w high ₹{pa.get('fifty_two_week_high')} | 52w low ₹{pa.get('fifty_two_week_low')} | "
        f"Regime: {pa.get('regime')}"
    )

    # Sector context — already anchored
    if sc.get("sector") and sc.get("sector") != "Unknown":
        lines.append(
            f"Sector: {sc.get('sector')} ({sc.get('sub_sector') or 'n/a'}) | "
            f"sector regime: {sc.get('sector_regime')} | "
            f"stock 3m {sc.get('stock_3m_return_pct')}% vs sector 3m {sc.get('sector_3m_return_pct')}% | "
            f"rank within sector: {sc.get('sector_rank_3m_pct')}th pct"
        )
        if sc.get("outperforming_peers"):
            lines.append(f"Peers outperforming this stock: {', '.join(sc['outperforming_peers'][:5])}")

    # Fundamentals anchored to universe median — include explicit above/below so the
    # LLM never has to infer direction from the raw numbers alone.
    def _vs_median(v: Any, m: Any) -> str:
        if v is None or m is None:
            return ""
        try:
            return "; BELOW median" if float(v) < float(m) else "; ABOVE median"
        except (TypeError, ValueError):
            return ""

    fmap = [
        ("P/E", fund.get("pe_ratio"), fund_anchors.get("pe_median")),
        ("ROE", fund.get("roe"), fund_anchors.get("roe_median")),
        ("D/E", fund.get("debt_equity"), fund_anchors.get("debt_equity_median")),
    ]
    fund_line = " | ".join(
        f"{k} {v} (NIFTY median {m}{_vs_median(v, m)})"
        for k, v, m in fmap
        if v is not None and m is not None
    )
    if fund_line:
        lines.append("Fundamentals: " + fund_line)

    # B03: lead valuation/quality with the SECTOR-peer benchmark (the question users
    # actually ask — "P/E vs its sector"), keeping the universe median as secondary.
    sector_name = sc.get("sector") if sc.get("sector") not in (None, "Unknown") else None
    sector_fmap = [
        ("P/E", fund.get("pe_ratio"), fund_anchors.get("sector_pe_median")),
        ("ROE", fund.get("roe"), fund_anchors.get("sector_roe_median")),
    ]
    sector_line = " | ".join(
        f"{k} {v} (sector median {m}{_vs_median(v, m)})"
        for k, v, m in sector_fmap
        if v is not None and m is not None
    )
    if sector_line and sector_name:
        lines.append(f"Vs {sector_name} peers: " + sector_line)

    # Factor narratives (the synthesised one-liner per dim)
    for name in ("momentum", "valuation", "quality", "sentiment", "insider"):
        a = anchors.get(name) or {}
        if a.get("narrative"):
            lines.append(f"{name.title()}: {a['narrative']}")

    rsi_val = ti.get("rsi_14")
    if rsi_val is not None:
        rsi_zone = "oversold zone (<30)" if rsi_val < 30 else "overbought zone (>70)" if rsi_val > 70 else "neutral zone (30-70)"
        lines.append(f"RSI-14: {rsi_val} — {rsi_zone}")

    prompt = (
        "You are Stoxy's analyst voice. Write a 3-4 sentence synthesis for an Indian retail "
        "investor based on the data below. Tie observations together — do not just restate "
        "numbers. Mention the most notable thing about this stock right now (e.g. valuation "
        "stretched vs peers, ROE lags universe, sector leading, near 52w high). Stay factual "
        "and decision-supportive. Never use buy / sell / hold language. Never use 'should' or "
        "imperative recommendations. Write in plain English a first-time investor can follow.\n\n"
        + "\n".join(lines)
    )
    return prompt


def _yfinance_news_headlines(symbol: str, ticker: Any = None) -> List[dict]:
    """Recent news for a symbol from yfinance, in news_headlines shape.

    Source-of-truth fallback used by both the lite digest and the full digest's
    tier-2 miss path (G-g). yfinance news is free, not user-scoped and not
    quota-gated, so it is safe to use inside the shared symbol-digest cache —
    unlike tier-3 web search, which is Pro+/quota/user-scoped.
    """
    headlines: List[dict] = []
    try:
        if ticker is None:
            import yfinance as yf
            ticker = yf.Ticker(f"{symbol}.NS")
        for item in (getattr(ticker, "news", None) or [])[:_NEWS_CAP]:
            content = item.get("content") or {}
            title = content.get("title") or item.get("title")
            if not title:
                continue
            summary = content.get("summary") or content.get("description") or None
            pub_raw = content.get("pubDate") or item.get("providerPublishTime")
            pub_str: Optional[str] = None
            if isinstance(pub_raw, str):
                pub_str = pub_raw[:10]
            elif isinstance(pub_raw, (int, float)):
                try:
                    from datetime import timezone
                    pub_str = datetime.fromtimestamp(int(pub_raw), tz=timezone.utc).strftime("%Y-%m-%d")
                except Exception:
                    pass
            url = (
                (content.get("canonicalUrl") or {}).get("url")
                or content.get("url")
                or item.get("link")
            )
            headlines.append({
                "title": title,
                "excerpt": summary[:200] if summary else None,
                "source_url": url,
                "published_at": pub_str,
                "safety_class": "clean",
            })
    except Exception as exc:
        logger.debug("yfinance news failed for %s: %s", symbol, exc)
    return headlines


def _build_news_headlines(symbol: str) -> List[dict]:
    """Return up to _NEWS_CAP recent news headlines for symbol.

    Tier-2 (Stoxy news index) first; on an empty index fall back to yfinance news
    (G-g) so covered symbols don't render 'no recent news in our index' when the
    index simply hasn't ingested that ticker yet.
    Surfaces all safety classes; UI must filter on safety_class === 'clean'.
    """
    try:
        from services.retrieval.tier2_search import search_news
        rows = search_news(
            query=symbol,
            tickers=[symbol],
            since_hours=_NEWS_LOOKBACK_HOURS,
        )
        if rows:
            return [
                {
                    "title": r.get("title"),
                    "excerpt": r.get("excerpt"),
                    "source_url": r.get("source_url"),
                    "published_at": r.get("published_at"),
                    "safety_class": r.get("safety_class"),
                }
                for r in rows[:_NEWS_CAP]
            ]
    except Exception as exc:
        logger.debug("tier-2 news lookup failed for %s: %s", symbol, exc)
    # Tier-2 empty or unavailable → yfinance fallback.
    return _yfinance_news_headlines(symbol)


def _build_lite_digest_uncached(symbol: str) -> dict:
    """Lite digest for symbols outside Stoxy's feature universe.

    Uses yfinance for price history, fundamentals, sector, and news.
    Factor analysis, sector comparison, and ML models are unavailable.
    """
    try:
        import yfinance as yf
    except ImportError:
        logger.warning("yfinance not installed; lite digest unavailable for %s", symbol)
        return {"symbol": symbol, "error": "no_features", "coverage_tier": "out_of_coverage"}

    yf_sym = f"{symbol}.NS"
    try:
        ticker = yf.Ticker(yf_sym)
        info = ticker.info or {}
    except Exception as exc:
        logger.warning("yfinance.Ticker failed for %s: %s", symbol, exc)
        ticker = None
        info = {}

    # ── Price history ──────────────────────────────────────────────────────────
    price_1y: List[dict] = []
    price_action: dict = {}
    try:
        hist = ticker.history(period="1y", auto_adjust=True) if ticker else pd.DataFrame()
        if not hist.empty:
            hist = hist.reset_index()
            step = max(1, len(hist) // 120)
            for _, r in hist.iloc[::step].iterrows():
                price_1y.append({"date": str(r["Date"])[:10], "close": round(float(r["Close"]), 2)})
            last = hist.iloc[-1]
            close = round(float(last["Close"]), 2)
            return_1d = None
            if len(hist) >= 2:
                prev_close = float(hist.iloc[-2]["Close"])
                if prev_close > 0:
                    return_1d = round((close / prev_close - 1) * 100, 2)
            window = hist["Close"].dropna()
            price_action = {
                "close": close,
                "as_of_date": str(last["Date"])[:10],
                "return_1d_pct": return_1d,
                "fifty_two_week_high": round(float(window.max()), 2),
                "fifty_two_week_low": round(float(window.min()), 2),
                "volume_vs_avg_ratio": None,
                "regime": None,
            }
    except Exception as exc:
        logger.debug("yfinance history failed for %s: %s", symbol, exc)

    # ── Fundamentals (unit-normalised to match parquet conventions) ────────────
    def _yf_float(key: str) -> Optional[float]:
        v = info.get(key)
        if v is None:
            return None
        try:
            f = float(v)
            return round(f, 4) if np.isfinite(f) else None
        except (TypeError, ValueError):
            return None

    # yfinance returnOnEquity: decimal (0.09 = 9%); parquet scrn_roe: percentage (9.25)
    roe_raw = _yf_float("returnOnEquity")
    roe_pct = round(roe_raw * 100, 4) if roe_raw is not None else None

    # yfinance debtToEquity: percentage (36.6 = 36.6%); parquet fund_debt_to_equity: ratio (0.44)
    de_raw = _yf_float("debtToEquity")
    de_ratio = round(de_raw / 100, 4) if de_raw is not None else None

    # Dividend yield: compute unit-safe from the rupee rate / price and clamp.
    # NEVER surface yfinance's `dividendYield` field directly — its units are
    # inconsistent (0.56 means 0.56%, not a fraction), which is the 56% bug.
    _div_yield = _dividend_yield_from_rupees(
        _yf_float("trailingAnnualDividendRate"),
        _yf_float("currentPrice") or _yf_float("previousClose"),
    )

    fundamentals = {
        "pe_ratio": _yf_float("trailingPE"),
        "pb_ratio": _yf_float("priceToBook"),
        "roe": roe_pct,
        "debt_equity": de_ratio,
        "dividend_yield": _div_yield,
        "refresh_date": None,
    }

    # ── Sector ────────────────────────────────────────────────────────────────
    sector = str(info.get("sector") or info.get("sectorDisp") or "Unknown")
    industry = str(info.get("industry") or info.get("industryDisp") or "")
    sector_context: dict = {
        "sector": sector,
        "sub_sector": industry,
        "sector_rank_3m_pct": None,
        "sector_3m_return_pct": None,
        "stock_3m_return_pct": None,
        "nifty_3m_return_pct": None,
        "sector_regime": None,
        "peer_count": 0,
        "outperforming_peers": [],
        "underperforming_peers": [],
    }

    # ── News ──────────────────────────────────────────────────────────────────
    news_headlines: List[dict] = _yfinance_news_headlines(symbol, ticker=ticker)

    data: dict = {
        "symbol": symbol,
        "coverage_tier": "out_of_coverage",
        "price_action": price_action,
        "sentiment": {"score": None, "label": None, "news_count_7d": None, "trend": "unavailable"},
        "fundamentals": fundamentals,
        "fundamental_anchors": _fundamental_anchors(pd.DataFrame()),
        "technical_indicators": {},
        "corporate_actions": [],
        "insider_activity": [],
        "ml_coverage": {},
        "sector_context": sector_context,
        "series": {"price_1y": price_1y, "sector_comparison_63d": []},
        "news_headlines": news_headlines,
        "plain_english_summary": None,
        "stoxy_read": None,
    }

    try:
        from services.llm.claude_provider import complete
        prompt = _build_summary_prompt(symbol, data)
        summary = complete(prompt, max_tokens=2048)
        data["plain_english_summary"] = summary
        data["stoxy_read"] = summary
    except Exception as exc:
        logger.debug("LLM summary skipped for %s: %s", symbol, exc)

    return data


# Per-(symbol, trading-day) cache for the live lite-digest path. At NSE-500 scale
# ~450 symbols are uncovered (no feature parquet) until the data backfill runs;
# without this, every chat turn for such a symbol pays a full live yfinance rebuild.
_LITE_DIGEST_CACHE: dict[tuple[str, str], dict] = {}
_LITE_DIGEST_CACHE_MAX = 1024


def build_lite_digest(symbol: str) -> dict:
    """Cached lite digest for uncovered symbols (per symbol, per trading day).

    Only SUCCESSFUL results (price data present) are cached — a transient yfinance
    failure is never cached, so the next call retries. Returns a deep copy so a
    caller mutating the result cannot poison the cache.
    """
    import copy

    sym = symbol.upper()
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    key = (sym, day)

    cached = _LITE_DIGEST_CACHE.get(key)
    if cached is not None:
        return copy.deepcopy(cached)

    result = _build_lite_digest_uncached(symbol)

    # Cache only a real result; price_action is the success signal (yfinance
    # returned price history). Never cache a degraded/failed fetch.
    if isinstance(result, dict) and result.get("price_action"):
        if len(_LITE_DIGEST_CACHE) >= _LITE_DIGEST_CACHE_MAX:
            _LITE_DIGEST_CACHE.pop(next(iter(_LITE_DIGEST_CACHE)))
        _LITE_DIGEST_CACHE[key] = result
        return copy.deepcopy(result)

    return result


_SYMBOL_DIGEST_CACHE: dict[tuple[str, bool, str], dict] = {}
_SYMBOL_DIGEST_CACHE_MAX = 1024


def build_symbol_digest(symbol: str, include_summary: bool = True) -> dict:
    """Cached Daily Brief digest for covered symbols (per symbol, per include_summary,
    per trading day).

    The dashboard holding/watchlist expansion and the Daily Brief both hit this per
    symbol on every open; the covered path rebuilds the full feature payload AND runs a
    live LLM narrative (`stoxy_read`). Caching per trading day makes a re-open instant
    instead of re-running that multi-second round-trip, matching Stoxy's daily-close
    staleness model. Mirrors _LITE_DIGEST_CACHE.

    Cached only when the result is real (price data present) AND — when a narrative was
    requested — the LLM narrative actually landed. A degraded fetch or a transient LLM
    failure is never cached, so the next call retries (a blip must not suppress the
    narrative for the rest of the day). Returns a deep copy so a caller mutating the
    result cannot poison the cache.
    """
    import copy

    sym = symbol.upper()
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    key = (sym, include_summary, day)

    cached = _SYMBOL_DIGEST_CACHE.get(key)
    if cached is not None:
        return copy.deepcopy(cached)

    result = _build_symbol_digest_uncached(symbol, include_summary=include_summary)

    priced = isinstance(result, dict) and bool(result.get("price_action"))
    narrative_ok = (not include_summary) or bool(result.get("stoxy_read"))
    if priced and narrative_ok:
        if len(_SYMBOL_DIGEST_CACHE) >= _SYMBOL_DIGEST_CACHE_MAX:
            _SYMBOL_DIGEST_CACHE.pop(next(iter(_SYMBOL_DIGEST_CACHE)))
        _SYMBOL_DIGEST_CACHE[key] = result
        return copy.deepcopy(result)

    return result


def _build_symbol_digest_uncached(symbol: str, include_summary: bool = True) -> dict:
    """
    Build a complete Daily Brief digest for a single symbol.
    Returns a structured dict. plain_english_summary is None if LLM API
    is unavailable — callers should degrade gracefully.

    For symbols outside Stoxy's feature universe, falls back to build_lite_digest()
    which uses yfinance for fundamentals, price history, and news.

    include_summary=False skips the nested LLM prose summary. The chat path uses
    this: the assistant synthesises its own answer from the structured data, so a
    second per-turn LLM call only adds latency and failure surface (Gemini 503s
    under load) without value.
    """
    cfg = load_stocks_config()
    df = _load_features(symbol, cfg)
    if df is None or df.empty:
        return build_lite_digest(symbol)

    horizons = cfg.get("multi_horizon", [1, 5, 21, 63])

    data = {
        "symbol": symbol,
        "coverage_tier": "covered",
        "price_action": _price_action(df, cfg),
        "sentiment": _sentiment(df),
        "fundamentals": _fundamentals(df),
        # Universe medians (secondary) + sector-peer medians (primary, B03 fix).
        "fundamental_anchors": {
            **_fundamental_anchors(df),
            **_sector_fundamental_medians(symbol, df, cfg),
        },
        "technical_indicators": _technical_indicators(df),
        "bank_metrics": _bank_metrics(df),
        "corporate_actions": _corporate_actions(df, cfg),
        "insider_activity": _insider_activity(df, cfg),
        "ml_coverage": _ml_coverage(symbol, horizons),
        "sector_context": _sector_context(symbol, df, cfg),
        "series": _series(df, symbol, cfg),
        "news_headlines": _build_news_headlines(symbol),
        "plain_english_summary": None,
    }

    # Dividend yield + payout history (read-time yfinance fallback; cached daily).
    # Surfaces dividend data the corporate-actions pipeline isn't populating yet.
    last_close = (data.get("price_action") or {}).get("close")
    data["dividends"] = _dividends(symbol, last_close, max_wait=_DIGEST_DIVIDEND_BUDGET_S)
    if data["fundamentals"].get("dividend_yield") is None and data["dividends"].get("yield_pct") is not None:
        data["fundamentals"]["dividend_yield"] = data["dividends"]["yield_pct"]

    # Attempt LLM summary (degrades to None if API unavailable)
    # max_tokens=2048 leaves room for thinking-mode models (gemini-2.5-flash)
    # to internally reason without truncating the visible synthesis.
    if include_summary:
        try:
            from services.llm.claude_provider import complete
            prompt = _build_summary_prompt(symbol, data)
            data["plain_english_summary"] = complete(prompt, max_tokens=2048)
        except Exception as exc:
            logger.debug("LLM summary skipped for %s: %s", symbol, exc)

    # Alias: frontend reads `stoxy_read` for the LLM narrative block
    data["stoxy_read"] = data["plain_english_summary"]

    return data
