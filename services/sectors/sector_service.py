"""
Sector service — data aggregation layer for the /sectors API.

Reads from:
  - stocks/config/sector_map.yaml          (taxonomy via core.sector_taxonomy)
  - stocks/outputs/ohlcv_raw/              (NIFTY sectoral index OHLCV parquets)
  - stocks/outputs/features/              (per-symbol feature parquets for breadth/
                                           dispersion/rank/return columns built by
                                           build_sector_features)

All functions are stateless and read-only — no DB, no model inference.
"""

import logging
import os
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from core.config import load_stocks_config

logger = logging.getLogger("stoxy.sectors")

# An index moving >25% in a single session is a data error, not a market move —
# NSE index circuit breakers halt trading well before that. Bars breaching this
# are dropped at read time so corrupt EOD bars can never poison sector returns.
_MAX_INDEX_DAILY_MOVE = 0.25
# A sectoral index 3m return beyond ±75% is implausible (strong Indian sector
# rallies run 30–60%/quarter; beyond 75% means corrupt data, not signal).
_MAX_PLAUSIBLE_3M = 0.75
# An index whose 3m return diverges from its own equal-weight constituent return
# by more than this (absolute return) is not trustworthy even when its magnitude
# looks plausible — the constituents come from our independently fetched/validated
# stock data and referee upstream (yfinance) index defects. Generous, because our
# constituent set is a NIFTY-50 subset and equal-weighted, so legitimate
# cap-weight/membership divergence is tolerated; only gross errors (e.g. a wrong
# index series) trip it. Override: STOXY_INDEX_CONSTITUENT_MAX_DIVERGENCE.
_MAX_INDEX_CONSTITUENT_DIVERGENCE = float(
    os.getenv("STOXY_INDEX_CONSTITUENT_MAX_DIVERGENCE", "0.30")
)
from core.sector_taxonomy import (
    get_sector_index_symbol,
    get_sector_index_label,
    list_sectors,
    list_symbols_in_sector,
    list_sub_sectors,
    list_symbols_in_sub_sector,
    load_sector_taxonomy,
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _ohlcv_path(yf_symbol: str, ohlcv_dir: str) -> str:
    return os.path.join(ohlcv_dir, f"{yf_symbol.lstrip('^')}_ohlcv.parquet")


_MAX_SANITIZE_ITERS = 50


def _sanitize_index_close(df: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
    """Drop bars with an impossible single-day move (>_MAX_INDEX_DAILY_MOVE).

    Sectoral-index OHLCV parquets occasionally pick up corrupt EOD bars from a
    transient yfinance routing glitch (a ~4x spike or a ~50% crash). Such bars
    poison every downstream return. We remove them at read time so the series
    self-heals without a re-fetch.

    ITERATIVE (not single-pass): a single pass only catches the *first* bar of a
    sustained level shift. When the corruption is two or more consecutive bars at
    a new level (e.g. CNXPHARMA 49043 -> 24147 -> 24282), the first bad bar trips
    the daily cap and is dropped, but the second bar's move *relative to the first
    bad bar* is small, so a single pass leaves a 49043 -> 24282 discontinuity that
    a 3m return reads as a real -50%. We therefore re-evaluate after each drop
    until no retained consecutive pair breaches the daily cap, which peels the
    entire corrupt segment. Real index bars never breach 25%/day, so a clean
    series iterates zero times.
    """
    if df is None or len(df) < 2:
        return df
    work = df.reset_index(drop=True)
    dropped_total = 0
    for _ in range(_MAX_SANITIZE_ITERS):
        close = work["close"].astype(float)
        bad = close.pct_change().abs() > _MAX_INDEX_DAILY_MOVE
        if not bad.any():
            break
        work = work[~bad].reset_index(drop=True)
        dropped_total += int(bad.sum())
        if len(work) < 2:
            break
    if dropped_total:
        logger.warning(
            "sector index sanitizer dropped %d implausible bar(s) (>%.0f%% daily move, iterative)",
            dropped_total, _MAX_INDEX_DAILY_MOVE * 100,
        )
    return work


# --- Cross-contamination guard (wrong-index fetch) ---------------------------
# yfinance intermittently returns one index's series under another ticker (e.g.
# CNXMETAL fetched but populated with CNXAUTO data, 1-day shifted). The result is
# a PLAUSIBLE return from the WRONG index — no magnitude/daily-move guard can
# catch it. We detect it structurally: if two sectoral-index files share almost
# all of their (rounded) close values, one is a copy of the other. The check is
# lag-invariant (compares value SETS, so a shifted copy is still caught) and has
# effectively zero false positives — two genuinely different indices never share
# exact close values. Both members of a duplicate pair are flagged untrustworthy
# and degrade to the equal-weight constituent average.
_CONTAMINATION_OVERLAP = 0.90
_contam_cache: Dict[str, tuple] = {}


def _index_close_value_set(path: str) -> frozenset:
    try:
        df = pd.read_parquet(path, columns=["close"])
        s = pd.to_numeric(df["close"], errors="coerce").dropna()
        if len(s) < 30:
            return frozenset()
        return frozenset(np.round(s.to_numpy(), 1).tolist())
    except Exception:
        return frozenset()


def _contaminated_index_symbols(ohlcv_dir: str) -> frozenset:
    """Return the set of sectoral-index file keys (yf symbol without '^') that
    duplicate another index's close series. Cached per (dir, file-mtimes)."""
    try:
        taxonomy = load_sector_taxonomy()
        sectors = sorted(
            set(e.get("sector") for e in taxonomy["mapping"].values() if e.get("sector"))
        )
    except Exception:
        return frozenset()

    files: Dict[str, str] = {}
    for sector in sectors:
        yf_sym = get_sector_index_symbol(sector)
        if not yf_sym:
            continue
        key = yf_sym.lstrip("^")
        if key in files:
            continue
        path = _ohlcv_path(yf_sym, ohlcv_dir)
        if os.path.isfile(path):
            files[key] = path
    if not files:
        return frozenset()

    sig = tuple(sorted((k, os.path.getmtime(p)) for k, p in files.items()))
    cached = _contam_cache.get(ohlcv_dir)
    if cached and cached[0] == sig:
        return cached[1]

    sets = {k: _index_close_value_set(p) for k, p in files.items()}
    keys = [k for k, v in sets.items() if v]
    contaminated: set = set()
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = sets[keys[i]], sets[keys[j]]
            denom = min(len(a), len(b))
            if denom == 0:
                continue
            overlap = len(a & b) / denom
            if overlap > _CONTAMINATION_OVERLAP:
                contaminated.add(keys[i])
                contaminated.add(keys[j])
                logger.error(
                    "sector index contamination: %s and %s share %.0f%% of close "
                    "values — one is a copy of the other; both suppressed "
                    "(degrading to constituents). Re-fetch the indices.",
                    keys[i], keys[j], overlap * 100,
                )
    result = frozenset(contaminated)
    _contam_cache[ohlcv_dir] = (sig, result)
    return result


def _load_index_df(sector: str, ohlcv_dir: str) -> Optional[pd.DataFrame]:
    yf_sym = get_sector_index_symbol(sector)
    if not yf_sym:
        return None
    path = _ohlcv_path(yf_sym, ohlcv_dir)
    if not os.path.isfile(path):
        return None
    # Cross-contamination guard: if this index file duplicates another sector's
    # index (a wrong-index fetch), it is untrustworthy even though its returns
    # look plausible. Degrade to constituents instead of serving the wrong index.
    if yf_sym.lstrip("^") in _contaminated_index_symbols(ohlcv_dir):
        logger.warning(
            "sector %s index %s flagged contaminated — using constituent fallback",
            sector, yf_sym,
        )
        return None
    try:
        df = pd.read_parquet(path, columns=["Date", "close"])
        df["Date"] = pd.to_datetime(df["Date"])
        df = df.dropna(subset=["Date", "close"]).sort_values("Date").reset_index(drop=True)
        return _sanitize_index_close(df)
    except Exception:
        return None


def _index_returns(df: pd.DataFrame) -> Dict[str, Optional[float]]:
    """Compute 1d/5d/21d/63d simple returns from sector index close series."""
    close = df["close"]
    n = len(close)

    def _ret(window: int) -> Optional[float]:
        if n < window + 1:
            return None
        p0 = float(close.iloc[-window - 1])
        p1 = float(close.iloc[-1])
        return round((p1 - p0) / p0 * 100, 2) if p0 > 0 else None

    return {
        "latest_close": round(float(close.iloc[-1]), 2),
        "return_1d_pct":  _ret(1),
        "return_1w_pct":  _ret(5),
        "return_1m_pct":  _ret(21),
        "return_3m_pct":  _ret(63),
    }


def _load_symbol_sector_row(symbol: str, features_dir: str) -> Optional[pd.Series]:
    """Load the last row of a symbol's feature parquet (sector columns)."""
    path = os.path.join(features_dir, f"{symbol}_features.parquet")
    if not os.path.isfile(path):
        return None
    try:
        cols = [c for c in [
            "date", "close",
            "sector_breadth_50d_pct", "sector_dispersion_21d",
            "sector_rank_3m", "sub_sector_rank_3m",
            "sector_index_return_1d", "sector_momentum_3m",
        ]]
        df = pd.read_parquet(path)
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.dropna(subset=["date"]).sort_values("date")
        return df.iloc[-1] if not df.empty else None
    except Exception:
        return None


def _sector_regime_from_row(row: Optional[pd.Series], history_df: Optional[pd.DataFrame] = None) -> str:
    if row is None:
        return "SIDEWAYS_SECTOR"
    try:
        dispersion = row.get("sector_dispersion_21d")
        if dispersion is not None and not pd.isna(dispersion) and history_df is not None:
            col = history_df["sector_dispersion_21d"].dropna()
            if len(col) >= 10:
                threshold = float(col.quantile(0.75))
                if float(dispersion) > threshold:
                    return "HIGH_VOL_SECTOR"

        momentum = row.get("sector_momentum_3m")
        if momentum is not None and not pd.isna(momentum):
            if abs(float(momentum)) >= 0.05:
                return "TRENDING_SECTOR"

        return "SIDEWAYS_SECTOR"
    except Exception:
        return "SIDEWAYS_SECTOR"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_all_sectors_summary(cfg: Optional[dict] = None) -> List[Dict[str, Any]]:
    """
    Return a summary for every sector: index stats, breadth, dispersion, regime.
    Fields are None when data is unavailable (index parquet not yet fetched).
    """
    cfg = cfg or load_stocks_config()
    base_dir = cfg.get("output_dir", "stocks/outputs")
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    features_dir = os.path.join(base_dir, "features")

    taxonomy = load_sector_taxonomy()
    mapping = taxonomy["mapping"]

    sectors = sorted(
        set(entry.get("sector") for entry in mapping.values() if entry.get("sector"))
    )

    results = []
    for sector in sectors:
        symbols = list_symbols_in_sector(sector)
        sub_sectors = sorted(set(
            entry.get("sub_sector") or sector
            for sym, entry in mapping.items()
            if entry.get("sector") == sector
        ))

        # Sector index stats
        idx_df = _load_index_df(sector, ohlcv_dir)
        if idx_df is not None and not idx_df.empty:
            stats = _index_returns(idx_df)
        else:
            stats = {k: None for k in ["latest_close", "return_1d_pct", "return_1w_pct", "return_1m_pct", "return_3m_pct"]}

        # Breadth/dispersion from first available constituent parquet
        breadth = None
        dispersion = None
        regime = "SIDEWAYS_SECTOR"
        for sym in symbols:
            row = _load_symbol_sector_row(sym, features_dir)
            if row is not None:
                b = row.get("sector_breadth_50d_pct")
                d = row.get("sector_dispersion_21d")
                if b is not None and not pd.isna(b):
                    breadth = round(float(b), 4)
                if d is not None and not pd.isna(d):
                    dispersion = round(float(d), 6)
                # load full df for regime quantile
                path = os.path.join(features_dir, f"{sym}_features.parquet")
                try:
                    hist_df = pd.read_parquet(path)
                    regime = _sector_regime_from_row(row, hist_df)
                except Exception:
                    regime = _sector_regime_from_row(row)
                break

        results.append({
            "sector": sector,
            "sub_sectors": sub_sectors,
            "constituent_count": len(symbols),
            "sector_index": get_sector_index_symbol(sector),
            "sector_index_label": get_sector_index_label(sector),
            **stats,
            "breadth_50d_pct": breadth,
            "dispersion_21d": dispersion,
            "regime": regime,
        })

    return results


def get_sector_detail(sector_name: str, cfg: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """
    Full detail for one sector: index stats, symbol rankings, top/bottom movers.
    Returns None if the sector is not in the taxonomy.
    """
    cfg = cfg or load_stocks_config()
    base_dir = cfg.get("output_dir", "stocks/outputs")
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    features_dir = os.path.join(base_dir, "features")

    taxonomy = load_sector_taxonomy()
    mapping = taxonomy["mapping"]

    all_sectors = set(entry.get("sector") for entry in mapping.values())
    if sector_name not in all_sectors:
        return None

    symbols = list_symbols_in_sector(sector_name)
    sub_sectors = sorted(set(
        entry.get("sub_sector") or sector_name
        for sym, entry in mapping.items()
        if entry.get("sector") == sector_name
    ))

    # Sector index stats
    idx_df = _load_index_df(sector_name, ohlcv_dir)
    if idx_df is not None and not idx_df.empty:
        idx_stats = {
            "yf_symbol": get_sector_index_symbol(sector_name),
            "nse_label": get_sector_index_label(sector_name),
            **_index_returns(idx_df),
        }
    else:
        idx_stats = {
            "yf_symbol": get_sector_index_symbol(sector_name),
            "nse_label": get_sector_index_label(sector_name),
            "latest_close": None,
            "return_1d_pct": None,
            "return_1w_pct": None,
            "return_1m_pct": None,
            "return_3m_pct": None,
        }

    # Per-symbol data
    symbol_rankings = []
    breadth = None
    dispersion = None
    regime = "SIDEWAYS_SECTOR"

    for sym in symbols:
        path = os.path.join(features_dir, f"{sym}_features.parquet")
        if not os.path.isfile(path):
            continue
        try:
            df = pd.read_parquet(path)
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            df = df.dropna(subset=["date"]).sort_values("date")
            if df.empty:
                continue
            row = df.iloc[-1]

            sub_sector = str(mapping.get(sym, {}).get("sub_sector") or sector_name)
            rank_3m = row.get("sector_rank_3m")
            sub_rank_3m = row.get("sub_sector_rank_3m")
            close = float(row.get("close") or 0)

            # Compute 1d return from last two rows
            ret_1d = None
            if len(df) >= 2:
                p0 = float(df["close"].iloc[-2])
                p1 = float(df["close"].iloc[-1])
                if p0 > 0:
                    ret_1d = round((p1 - p0) / p0 * 100, 2)

            symbol_rankings.append({
                "symbol": sym,
                "sub_sector": sub_sector,
                "close": round(close, 2),
                "sector_rank_3m": round(float(rank_3m), 4) if rank_3m is not None and not pd.isna(rank_3m) else None,
                "sub_sector_rank_3m": round(float(sub_rank_3m), 4) if sub_rank_3m is not None and not pd.isna(sub_rank_3m) else None,
                "return_1d_pct": ret_1d,
            })

            # Breadth/dispersion from first symbol with valid values
            if breadth is None:
                b = row.get("sector_breadth_50d_pct")
                if b is not None and not pd.isna(b):
                    breadth = round(float(b), 4)
            if dispersion is None:
                d = row.get("sector_dispersion_21d")
                if d is not None and not pd.isna(d):
                    dispersion = round(float(d), 6)
            if breadth is not None or dispersion is not None:
                regime = _sector_regime_from_row(row, df)

        except Exception:
            continue

    symbol_rankings.sort(key=lambda x: x.get("sector_rank_3m") or 0, reverse=True)

    top_movers = sorted(
        [s for s in symbol_rankings if s["return_1d_pct"] is not None],
        key=lambda x: x["return_1d_pct"],
        reverse=True,
    )[:5]
    bottom_movers = sorted(
        [s for s in symbol_rankings if s["return_1d_pct"] is not None],
        key=lambda x: x["return_1d_pct"],
    )[:5]

    return {
        "sector": sector_name,
        "sub_sectors": sub_sectors,
        "constituents": symbols,
        "index_stats": idx_stats,
        "breadth_50d_pct": breadth,
        "dispersion_21d": dispersion,
        "regime": regime,
        "symbol_rankings": symbol_rankings,
        "top_movers_today": top_movers,
        "bottom_movers_today": bottom_movers,
    }


def get_sector_movers(sector_name: str, window: str = "1d", cfg: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """
    Top/bottom 5 within a sector for a given return window (1d, 1w, 1m).
    """
    cfg = cfg or load_stocks_config()
    base_dir = cfg.get("output_dir", "stocks/outputs")
    features_dir = os.path.join(base_dir, "features")

    taxonomy = load_sector_taxonomy()
    mapping = taxonomy["mapping"]
    all_sectors = set(entry.get("sector") for entry in mapping.values())
    if sector_name not in all_sectors:
        return None

    window_map = {"1d": 1, "1w": 5, "1m": 21}
    n_days = window_map.get(window, 1)
    symbols = list_symbols_in_sector(sector_name)

    movers = []
    for sym in symbols:
        path = os.path.join(features_dir, f"{sym}_features.parquet")
        if not os.path.isfile(path):
            continue
        try:
            df = pd.read_parquet(path, columns=["date", "close"])
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            df = df.dropna(subset=["date", "close"]).sort_values("date")
            if len(df) < n_days + 1:
                continue
            p0 = float(df["close"].iloc[-n_days - 1])
            p1 = float(df["close"].iloc[-1])
            if p0 <= 0:
                continue
            ret = round((p1 - p0) / p0 * 100, 2)
            movers.append({"symbol": sym, "return_pct": ret, "close": round(p1, 2)})
        except Exception:
            continue

    movers.sort(key=lambda x: x["return_pct"], reverse=True)
    return {
        "sector": sector_name,
        "window": window,
        "top_movers": movers[:5],
        "bottom_movers": list(reversed(movers[-5:])) if len(movers) >= 5 else list(reversed(movers)),
    }


def _constituent_3m_return(
    symbols: List[str], features_dir: str, lookback: int
) -> Optional[float]:
    """Equal-weight `lookback`-day return of a sector's constituents, from our own
    per-symbol feature parquets (independent of the yfinance index). Serves as both
    the fallback return and the cross-validation referee. None when fewer than two
    constituents have enough history."""
    rets: List[float] = []
    for sym in symbols:
        path = os.path.join(features_dir, f"{sym}_features.parquet")
        if not os.path.isfile(path):
            continue
        try:
            df = pd.read_parquet(path, columns=["date", "close"])
            df = df.dropna(subset=["close"]).sort_values("date")
            if len(df) >= lookback + 1:
                p0 = float(df["close"].iloc[-lookback - 1])
                p1 = float(df["close"].iloc[-1])
                if p0 > 0:
                    rets.append((p1 - p0) / p0)
        except Exception:
            continue
    if len(rets) >= 2:
        return float(np.mean(rets))
    return None


def get_rotation_snapshot(cfg: Optional[dict] = None) -> List[Dict[str, Any]]:
    """
    Ranked sector rotation snapshot: each sector's 3m return, data source, and
    BUY / HOLD / AVOID signal (top-3 / middle / bottom-3 by 3m return).

    Prefers real NIFTY sectoral index 3m return; falls back to equal-weight
    constituent average when index data is unavailable.
    """
    cfg = cfg or load_stocks_config()
    base_dir = cfg.get("output_dir", "stocks/outputs")
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    features_dir = os.path.join(base_dir, "features")

    taxonomy = load_sector_taxonomy()
    mapping = taxonomy["mapping"]
    all_sectors = sorted(set(entry.get("sector") for entry in mapping.values() if entry.get("sector")))

    LOOKBACK = 63
    sector_data = []
    for sector in all_sectors:
        symbols = list_symbols_in_sector(sector)
        if not symbols:
            continue

        # Independent constituent 3m return — computed from our own per-symbol
        # stock data (fetched/validated separately from the yfinance index). It
        # is BOTH the fallback AND a referee that cross-validates the index, so an
        # upstream (yfinance) index defect can't be served even when its magnitude
        # looks plausible.
        cons_ret = _constituent_3m_return(symbols, features_dir, LOOKBACK)

        # Try the real sector index first (already daily-sanitized + contamination
        # checked in _load_index_df). It is the more precise (cap-weighted) number
        # — but only trust it when it AGREES with the constituent referee.
        idx_df = _load_index_df(sector, ohlcv_dir)
        ret_3m = None
        source = "equal_weight_constituents"
        if idx_df is not None and len(idx_df) >= LOOKBACK + 1:
            p0 = float(idx_df["close"].iloc[-LOOKBACK - 1])
            p1 = float(idx_df["close"].iloc[-1])
            if p0 > 0:
                candidate = (p1 - p0) / p0
                plausible = abs(candidate) <= _MAX_PLAUSIBLE_3M
                agrees = (
                    cons_ret is None
                    or abs(candidate - cons_ret) <= _MAX_INDEX_CONSTITUENT_DIVERGENCE
                )
                if plausible and agrees:
                    ret_3m = candidate
                    source = "sector_index"
                elif not plausible:
                    logger.warning(
                        "sector %s index 3m return %.1f%% implausible — falling back to constituents",
                        sector, candidate * 100,
                    )
                else:  # plausible magnitude but disagrees with constituents
                    logger.warning(
                        "sector %s index 3m %.1f%% disagrees with constituent %.1f%% "
                        "(>%.0fpp) — index likely wrong, using constituents",
                        sector, candidate * 100, (cons_ret or 0.0) * 100,
                        _MAX_INDEX_CONSTITUENT_DIVERGENCE * 100,
                    )

        # Fallback: the independent constituent return.
        if ret_3m is None:
            ret_3m = cons_ret

        if ret_3m is None:
            continue

        # Final backstop: never serve an impossible number, even from constituents.
        if abs(ret_3m) > _MAX_PLAUSIBLE_3M:
            logger.warning(
                "sector %s 3m return %.1f%% (source=%s) implausible — suppressing from rotation",
                sector, ret_3m * 100, source,
            )
            continue

        sector_data.append({
            "sector": sector,
            "return_3m_pct": round(ret_3m * 100, 2),
            "data_source": source,
            "sector_index": get_sector_index_symbol(sector),
            "sector_index_label": get_sector_index_label(sector),
            "constituent_count": len(symbols),
        })

    # Rank and assign signals
    sector_data.sort(key=lambda x: x["return_3m_pct"], reverse=True)
    n = len(sector_data)
    top_n = min(3, n // 2)
    bot_n = min(3, n // 2)

    for i, row in enumerate(sector_data):
        if i < top_n:
            row["signal"] = "BUY"
        elif i >= n - bot_n:
            row["signal"] = "AVOID"
        else:
            row["signal"] = "HOLD"
        row["rank"] = i + 1

    return sector_data
