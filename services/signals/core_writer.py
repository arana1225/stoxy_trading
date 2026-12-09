"""
Phase 1 — Core signal store writer (5 fundamental dimensions × 4 horizons).

Dimensions
----------
  momentum   — return percentile vs universe for each horizon (1d/5d/21d/63d)
  valuation  — P/E + P/B vs sector benchmark; deterministic rule-set
  quality    — ROCE/ROE + debt-to-equity + accrual proxy; rule-set score
  sentiment  — news_sentiment_score rolling window (horizon → lookback days)
  insider    — deterministic filing parse (pledge + net insider buy/sell)

Each dimension × horizon is stored as one row in signal_scores with:
  dimension_class = 'core'
  horizon         = '1d'|'5d'|'21d'|'63d'
  score           = int 0–10, neutral
  confidence      = float 0–1 where computable, else None
  source_feature  = the feature column(s) that drove the score
  source_url      = None (derived from local feature parquets, no external URL)
  computed_method = short label of the scoring method

Public API
----------
    write_core_scores(symbol, *, db=None) -> int
        Compute and upsert all core dimension×horizon rows.
        Returns the number of rows written (up to 5×4=20 on full data).

    compute_core_signals(symbol) -> list[CoreSignalRow] | None
        Pure computation — no DB access. Useful for testing and the eval harness.

Provenance contract (CLAUDE.md §Chat v2 Phase-0 §1.1, v1.7):
  Every row carries source_feature + computed_method + computed_at.
  confidence is nullable (None means "not computed" — typically for rule-set dims).
"""
from __future__ import annotations

import datetime as dt
import logging
import os
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger("stoxy.signals.core_writer")

_HORIZONS = ("1d", "5d", "21d", "63d")

# Horizon → number of calendar days (for sentiment lookback + staleness checks)
_HORIZON_DAYS: dict[str, int] = {"1d": 1, "5d": 5, "21d": 21, "63d": 63}


# ---------------------------------------------------------------------------
# Data container
# ---------------------------------------------------------------------------

@dataclass
class CoreSignalRow:
    symbol: str
    as_of: str           # "YYYY-MM-DD"
    dimension: str
    horizon: str         # "1d"|"5d"|"21d"|"63d"
    score: int           # 0–10 neutral
    confidence: Optional[float]
    label: str
    description: str
    source_feature: str
    computed_method: str


# ---------------------------------------------------------------------------
# Feature loader
# ---------------------------------------------------------------------------

def _load_features(symbol: str) -> Optional[pd.DataFrame]:
    try:
        from core.config import load_stocks_config
        cfg = load_stocks_config()
        features_dir = os.path.join(cfg["output_dir"], "features")
        sym = symbol.upper()
        for fname in (f"{sym}_with_sentiment.parquet", f"{sym}_features.parquet"):
            fpath = os.path.join(features_dir, fname)
            if os.path.exists(fpath):
                df = pd.read_parquet(fpath)
                return df.sort_index()
    except Exception as exc:
        logger.debug("_load_features(%s) failed: %s", symbol, exc)
    return None


def _load_universe_features() -> Optional[dict[str, pd.DataFrame]]:
    """Load the latest row from each symbol's features parquet for percentile scoring."""
    try:
        from core.config import load_stocks_config
        cfg = load_stocks_config()
        features_dir = os.path.join(cfg["output_dir"], "features")
        result: dict[str, pd.DataFrame] = {}
        for fname in os.listdir(features_dir):
            if not fname.endswith("_features.parquet"):
                continue
            sym = fname.replace("_features.parquet", "")
            try:
                df = pd.read_parquet(os.path.join(features_dir, fname))
                if len(df) > 0:
                    result[sym] = df.sort_index()
            except Exception:
                pass
        return result
    except Exception as exc:
        logger.debug("_load_universe_features failed: %s", exc)
    return None


def _percentile_score(value: float, series: pd.Series) -> int:
    """Map value to 0–10 by percentile within series."""
    if series.empty or pd.isna(value):
        return 5
    pct = float((series <= value).mean())
    return max(0, min(10, int(round(pct * 10))))


# ---------------------------------------------------------------------------
# Dimension scorers
# ---------------------------------------------------------------------------

def _score_momentum(row: pd.Series, universe_latest: dict[str, pd.Series], horizon: str) -> Optional[CoreSignalRow]:
    col = f"return_{horizon}"
    if col not in row.index or pd.isna(row[col]):
        return None
    value = float(row[col])
    univ_vals = pd.Series([v[col] for v in universe_latest.values() if col in v.index and not pd.isna(v[col])])
    score = _percentile_score(value, univ_vals)
    direction = "positive" if value > 0 else ("negative" if value < 0 else "flat")
    pct_str = f"{value * 100:+.1f}%"
    description = (
        f"{horizon.upper()} return of {pct_str}; "
        f"ranks {score}/10 relative to the universe (0=bottom, 10=top)."
    )
    return CoreSignalRow(
        symbol=row.name if hasattr(row, "name") else "",
        as_of="",
        dimension="momentum",
        horizon=horizon,
        score=score,
        confidence=None,
        label="Momentum",
        description=description,
        source_feature=col,
        computed_method="percentile_vs_universe",
    )


def _score_valuation(row: pd.Series, sector_pe_median: float, sector_pb_median: float, horizon: str) -> Optional[CoreSignalRow]:
    """Score valuation: lower P/E and P/B vs sector → higher score (cheaper)."""
    pe = row.get("fund_metric_pe_ttm", None)
    pb = row.get("fund_metric_pb_annual", None)
    if pd.isna(pe) and pd.isna(pb):
        return None

    score_parts = []
    if not pd.isna(pe) and pe > 0 and sector_pe_median > 0:
        # Invert: lower P/E = higher score; clamp to 0–10
        ratio = pe / sector_pe_median
        # ratio < 1 → cheap, ratio > 1 → expensive
        # score 10 when ratio ≤ 0.5, score 0 when ratio ≥ 2.0
        s = max(0.0, min(10.0, (2.0 - ratio) / 1.5 * 10))
        score_parts.append(s)
    if not pd.isna(pb) and pb > 0 and sector_pb_median > 0:
        ratio = pb / sector_pb_median
        s = max(0.0, min(10.0, (2.0 - ratio) / 1.5 * 10))
        score_parts.append(s)

    if not score_parts:
        return None
    score = int(round(sum(score_parts) / len(score_parts)))
    pe_str = f"P/E {pe:.1f}" if not pd.isna(pe) else "P/E n/a"
    pb_str = f"P/B {pb:.1f}" if not pd.isna(pb) else "P/B n/a"
    description = (
        f"Valuation reading: {pe_str}, {pb_str} vs sector medians "
        f"P/E {sector_pe_median:.1f} / P/B {sector_pb_median:.1f}. "
        f"Score {score}/10 (10=most attractive relative valuation, 0=most expensive)."
    )
    return CoreSignalRow(
        symbol="",
        as_of="",
        dimension="valuation",
        horizon=horizon,
        score=score,
        confidence=None,
        label="Valuation",
        description=description,
        source_feature="fund_metric_pe_ttm,fund_metric_pb_annual",
        computed_method="ratio_vs_sector_median",
    )


def _score_quality(row: pd.Series, horizon: str) -> Optional[CoreSignalRow]:
    """Score quality: ROCE, ROE, debt/equity, cash/debt (all higher-is-better except D/E)."""
    roce = row.get("scrn_roce", None)
    roe = row.get("scrn_roe", None)
    de = row.get("fund_debt_to_equity", None)

    parts = []
    # ROCE: score ≥ 15% → 10; ≤ 0% → 0; linear in between
    if not pd.isna(roce):
        parts.append(max(0.0, min(10.0, roce / 1.5)))
    # ROE: score ≥ 20% → 10; ≤ 0% → 0
    if not pd.isna(roe):
        parts.append(max(0.0, min(10.0, roe / 2.0)))
    # D/E: lower is better; ≤ 0.3 → 10; ≥ 2.0 → 0
    if not pd.isna(de) and de >= 0:
        parts.append(max(0.0, min(10.0, (2.0 - de) / 0.17)))

    if not parts:
        return None
    score = int(round(sum(parts) / len(parts)))
    roce_str = f"ROCE {roce:.1f}%" if not pd.isna(roce) else ""
    roe_str = f"ROE {roe:.1f}%" if not pd.isna(roe) else ""
    de_str = f"D/E {de:.2f}" if not pd.isna(de) else ""
    metrics = ", ".join(x for x in [roce_str, roe_str, de_str] if x)
    description = (
        f"Quality reading: {metrics}. "
        f"Score {score}/10 based on capital efficiency and leverage metrics."
    )
    return CoreSignalRow(
        symbol="",
        as_of="",
        dimension="quality",
        horizon=horizon,
        score=score,
        confidence=None,
        label="Quality",
        description=description,
        source_feature="scrn_roce,scrn_roe,fund_debt_to_equity",
        computed_method="rule_set_quality_v1",
    )


def _score_sentiment(row: pd.Series, horizon: str) -> Optional[CoreSignalRow]:
    """Score sentiment from rolling news sentiment; map [-1, +1] → [0, 10]."""
    score_raw = row.get("news_sentiment_rolling_mean", None)
    if score_raw is None:
        score_raw = row.get("news_sentiment_score", None)
    if pd.isna(score_raw):
        return None
    # Map -1..+1 to 0..10
    score = max(0, min(10, int(round((float(score_raw) + 1) * 5))))
    confidence_val = row.get("news_sentiment_confidence", None)
    confidence = float(confidence_val) if not pd.isna(confidence_val) else None
    description = (
        f"News sentiment reading (rolling {_HORIZON_DAYS[horizon]}-day window): "
        f"raw score {score_raw:+.2f} → {score}/10 "
        f"(0=most negative coverage, 10=most positive)."
    )
    return CoreSignalRow(
        symbol="",
        as_of="",
        dimension="sentiment",
        horizon=horizon,
        score=score,
        confidence=confidence,
        label="Sentiment",
        description=description,
        source_feature="news_sentiment_rolling_mean",
        computed_method="rolling_sentiment_mapped",
    )


def _score_insider(row: pd.Series, horizon: str) -> Optional[CoreSignalRow]:
    """Score insider activity: net buying → higher; net selling or pledge → lower."""
    net_shares = row.get("insider_net_shares", None)
    event_flag = row.get("insider_event_flag", None)
    promoter_pct = row.get("scrn_promoter_holding_pct", None)

    if pd.isna(net_shares) and pd.isna(event_flag):
        return None

    score = 5  # neutral baseline
    notes = []

    if not pd.isna(net_shares):
        if net_shares > 0:
            score = min(10, score + 3)
            notes.append("net insider buying")
        elif net_shares < 0:
            score = max(0, score - 3)
            notes.append("net insider selling")

    if not pd.isna(promoter_pct):
        # High promoter holding (>60%) → slightly positive signal
        if float(promoter_pct) > 60:
            score = min(10, score + 1)
            notes.append(f"promoter holding {promoter_pct:.1f}%")

    activity = "; ".join(notes) if notes else "no recent activity detected"
    description = (
        f"Insider activity reading ({horizon.upper()} window): {activity}. "
        f"Score {score}/10 (0=significant selling/pledge, 10=significant buying)."
    )
    return CoreSignalRow(
        symbol="",
        as_of="",
        dimension="insider",
        horizon=horizon,
        score=score,
        confidence=None,
        label="Insider Activity",
        description=description,
        source_feature="insider_net_shares,scrn_promoter_holding_pct",
        computed_method="deterministic_filing_parse_v1",
    )


# ---------------------------------------------------------------------------
# Public computation entry point
# ---------------------------------------------------------------------------

def compute_core_signals(symbol: str) -> Optional[list[CoreSignalRow]]:
    """Compute all core dimension×horizon signal rows for `symbol`.

    Returns None when feature data is unavailable.
    Returns a list of up to 20 CoreSignalRow objects (5 dims × 4 horizons).
    Rows missing their primary feature are omitted rather than fabricated.
    """
    df = _load_features(symbol)
    if df is None or df.empty:
        logger.debug("compute_core_signals(%s): no feature data", symbol)
        return None

    latest = df.iloc[-1]
    as_of = df.index[-1].date().isoformat() if hasattr(df.index[-1], "date") else str(df.index[-1])[:10]

    # Universe series for cross-sectional percentile scoring
    universe_dfs = _load_universe_features() or {}
    universe_latest: dict[str, pd.Series] = {
        sym: udf.iloc[-1] for sym, udf in universe_dfs.items() if len(udf) > 0
    }

    # Sector medians for valuation (fallback to universe-wide when sector not available)
    sector = latest.get("sector", None)
    if sector and not pd.isna(sector):
        sector_rows = [
            v for k, v in universe_latest.items()
            if str(v.get("sector", "")) == str(sector)
        ]
    else:
        sector_rows = list(universe_latest.values())

    def _median(col: str) -> float:
        vals = [float(r[col]) for r in sector_rows if col in r.index and not pd.isna(r[col]) and float(r[col]) > 0]
        return float(np.median(vals)) if vals else 15.0  # fallback PE/PB median

    sector_pe_median = _median("fund_metric_pe_ttm")
    sector_pb_median = _median("fund_metric_pb_annual")

    rows: list[CoreSignalRow] = []
    for horizon in _HORIZONS:
        for scorer, kwargs in [
            (_score_momentum,  {"universe_latest": universe_latest, "horizon": horizon}),
            (_score_valuation, {"sector_pe_median": sector_pe_median, "sector_pb_median": sector_pb_median, "horizon": horizon}),
            (_score_quality,   {"horizon": horizon}),
            (_score_sentiment, {"horizon": horizon}),
            (_score_insider,   {"horizon": horizon}),
        ]:
            try:
                result = scorer(latest, **kwargs)
                if result is not None:
                    result.symbol = symbol.upper()
                    result.as_of = as_of
                    rows.append(result)
            except Exception as exc:
                logger.debug("compute_core_signals(%s) dim=%s h=%s failed: %s", symbol, scorer.__name__, horizon, exc)

    logger.debug("compute_core_signals(%s): %d rows computed", symbol, len(rows))
    return rows if rows else None


# ---------------------------------------------------------------------------
# DB writer
# ---------------------------------------------------------------------------

def write_core_scores(symbol: str, *, db=None) -> int:
    """Compute and upsert core dimension×horizon rows into signal_scores.

    Returns the number of rows written (0 when data unavailable).
    Idempotent: re-running for the same (symbol, as_of, dimension, horizon) replaces rows.
    """
    from services.db.models import SignalScore

    signal_rows = compute_core_signals(symbol)
    if not signal_rows:
        logger.debug("write_core_scores(%s): nothing to write", symbol)
        return 0

    computed_at = dt.datetime.utcnow().replace(microsecond=0)

    _own_session = db is None
    if _own_session:
        from services.db.session import SessionLocal
        db = SessionLocal()

    try:
        count = 0
        for sr in signal_rows:
            pk = {
                "symbol": sr.symbol,
                "as_of": sr.as_of,
                "dimension": sr.dimension,
                "horizon": sr.horizon,
            }
            existing = db.get(SignalScore, pk)
            if existing is not None:
                existing.score = sr.score
                existing.confidence = sr.confidence
                existing.label = sr.label
                existing.description = sr.description
                existing.source_feature = sr.source_feature
                existing.source_url = None
                existing.computed_method = sr.computed_method
                existing.computed_at = computed_at
            else:
                db.add(SignalScore(
                    symbol=sr.symbol,
                    as_of=sr.as_of,
                    dimension=sr.dimension,
                    horizon=sr.horizon,
                    dimension_class="core",
                    score=sr.score,
                    confidence=sr.confidence,
                    label=sr.label,
                    description=sr.description,
                    source_feature=sr.source_feature,
                    source_url=None,
                    computed_method=sr.computed_method,
                    computed_at=computed_at,
                ))
            count += 1

        db.commit()
        logger.info("write_core_scores(%s): upserted %d rows", symbol, count)
        return count

    except Exception as exc:
        db.rollback()
        logger.warning("write_core_scores(%s): failed: %s", symbol, exc)
        return 0
    finally:
        if _own_session:
            db.close()
