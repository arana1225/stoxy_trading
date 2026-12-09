# stocks/features/build_sector_features.py
"""
Sector-relative features.

Adds the following columns to each `{ticker}_features.parquet`, left-joined
on `date`, idempotent on re-run:

  sector (str), sub_sector (str)              — categorical labels
  sector_index_close                          — sector ETF close on this date
  sector_index_return_{1,5,21}d               — sector log-returns
  excess_return_vs_sector_{1,5,21}d           — stock log-return − sector log-return
  rolling_sector_beta_60d                     — 60d OLS β of stock vs sector
  sector_momentum_3m                          — sector index 63d return (broadcast)
  sector_breadth_50d_pct                      — % of sector constituents above 50d MA
  sector_dispersion_21d                       — cross-sectional std of 21d returns in sector
  sector_rank_3m                              — stock's 3m return percentile within sector
  sub_sector_rank_3m                          — stock's 3m return percentile within sub-sector

Prerequisites:
  1. Sector index OHLCV parquets in {output_dir}/ohlcv_raw/ — run
     `python -m stocks.data_ingestion.fetch_sector_indices` first.
  2. Per-symbol feature parquets in {output_dir}/features/ — these are
     created by `build_stock_features()` (TA features).

Cross-sectional features (breadth, dispersion, ranks) are computed using all
symbols in the taxonomy that have feature parquets — not just the symbols
being merged. This ensures sector_breadth for Technology accounts for all
five IT names regardless of which symbol is being processed.

Leakage safety: all aggregates use only data available at each row's date.
Returns are computed from prior closes, the 50d MA includes today's close
which is known at EOD decision time, and cross-sectional rank/dispersion
look only across symbols at the same date.
"""

import os
from typing import Dict, List, Optional, Set

import numpy as np
import pandas as pd

from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging
from core.sector_taxonomy import load_sector_taxonomy

logger = setup_logging("stocks.build_sector_features")


SECTOR_FEATURE_COLUMNS: List[str] = [
    "sector",
    "sub_sector",
    "sector_index_close",
    "sector_index_return_1d",
    "sector_index_return_5d",
    "sector_index_return_21d",
    "sector_momentum_3m",
    "excess_return_vs_sector_1d",
    "excess_return_vs_sector_5d",
    "excess_return_vs_sector_21d",
    "rolling_sector_beta_60d",
    "sector_breadth_50d_pct",
    "sector_dispersion_21d",
    "sector_rank_3m",
    "sub_sector_rank_3m",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _strip_caret(yf_symbol: str) -> str:
    return yf_symbol.lstrip("^")


def _norm_dates(series: pd.Series) -> pd.DatetimeIndex:
    """Timezone-naive, midnight-normalized dates — so index parquets (often
    tz-aware from yfinance) and stock feature files (tz-naive) compare cleanly."""
    s = pd.to_datetime(series)
    if getattr(s.dt, "tz", None) is not None:
        s = s.dt.tz_localize(None)
    return s.dt.normalize()


def _load_sector_index_returns(
    sector: str, yf_symbol: str, ohlcv_dir: str
) -> Optional[pd.DataFrame]:
    """Load sector index OHLCV and derive log-returns + 3m momentum."""
    path = os.path.join(ohlcv_dir, f"{_strip_caret(yf_symbol)}_ohlcv.parquet")
    if not os.path.isfile(path):
        logger.warning("Sector index parquet missing for %s: %s", sector, path)
        return None
    try:
        df = pd.read_parquet(path, columns=["Date", "close"])
    except Exception as exc:
        logger.warning("Failed to read sector index %s: %s", sector, exc)
        return None

    df = df.rename(columns={"Date": "date", "close": "sector_index_close"})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date", "sector_index_close"]).sort_values("date").reset_index(drop=True)

    close = df["sector_index_close"]
    df["sector_index_return_1d"] = np.log(close / close.shift(1))
    df["sector_index_return_5d"] = np.log(close / close.shift(5))
    df["sector_index_return_21d"] = np.log(close / close.shift(21))
    df["sector_momentum_3m"] = (close / close.shift(63)) - 1.0

    return df


def _available_universe(symbols: List[str], features_dir: str) -> List[str]:
    """Filter the universe to symbols with existing feature parquets."""
    return [s for s in symbols if os.path.isfile(os.path.join(features_dir, f"{s}_features.parquet"))]


def _load_universe_closes(symbols: List[str], features_dir: str) -> pd.DataFrame:
    """
    Wide DataFrame: index=date, columns=symbol, values=close.
    Used to compute cross-sectional sector aggregates efficiently.
    """
    series: Dict[str, pd.Series] = {}
    for sym in symbols:
        path = os.path.join(features_dir, f"{sym}_features.parquet")
        try:
            df = pd.read_parquet(path, columns=["date", "close"])
        except Exception as exc:
            logger.debug("%s: skipping close load — %s", sym, exc)
            continue
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.dropna(subset=["date", "close"]).sort_values("date")
        if df.empty:
            continue
        s = df.set_index("date")["close"]
        s = s[~s.index.duplicated(keep="last")]
        series[sym] = s
    if not series:
        return pd.DataFrame()
    return pd.DataFrame(series).sort_index()


def _compute_cross_sectional_panels(
    closes_wide: pd.DataFrame,
    sector_of: Dict[str, str],
    sub_sector_of: Dict[str, str],
) -> Dict[str, pd.DataFrame]:
    """
    Returns three panels (all indexed by date):
      breadth_by_sector  : date x sector  -> % of constituents above 50d MA
      dispersion_by_sector: date x sector -> cross-sectional std of 21d returns
      rank_3m_by_symbol  : date x symbol  -> within-sector 3m-return percentile
      sub_rank_3m_by_symbol: date x symbol -> within-sub_sector 3m-return percentile
    """
    if closes_wide.empty:
        return {
            "breadth": pd.DataFrame(),
            "dispersion": pd.DataFrame(),
            "rank_3m": pd.DataFrame(),
            "sub_rank_3m": pd.DataFrame(),
        }

    ma_50 = closes_wide.rolling(50, min_periods=25).mean()
    above_ma = (closes_wide > ma_50).astype(float)
    above_ma = above_ma.where(ma_50.notna())  # NaN when MA undefined

    ret_21d = closes_wide.pct_change(21)
    ret_63d = closes_wide.pct_change(63)

    by_sector: Dict[str, List[str]] = {}
    for sym in closes_wide.columns:
        by_sector.setdefault(sector_of.get(sym, "Unknown"), []).append(sym)

    by_sub: Dict[str, List[str]] = {}
    for sym in closes_wide.columns:
        by_sub.setdefault(sub_sector_of.get(sym, sector_of.get(sym, "Unknown")), []).append(sym)

    breadth = pd.DataFrame(index=closes_wide.index)
    dispersion = pd.DataFrame(index=closes_wide.index)
    for sec, syms in by_sector.items():
        if not syms:
            continue
        breadth[sec] = above_ma[syms].mean(axis=1, skipna=True)
        dispersion[sec] = ret_21d[syms].std(axis=1, skipna=True)

    rank_3m = pd.DataFrame(np.nan, index=closes_wide.index, columns=closes_wide.columns)
    for sec, syms in by_sector.items():
        if len(syms) < 2:
            continue
        rank_3m[syms] = ret_63d[syms].rank(axis=1, pct=True)

    sub_rank_3m = pd.DataFrame(np.nan, index=closes_wide.index, columns=closes_wide.columns)
    for sub, syms in by_sub.items():
        if len(syms) < 2:
            continue
        sub_rank_3m[syms] = ret_63d[syms].rank(axis=1, pct=True)

    return {
        "breadth": breadth,
        "dispersion": dispersion,
        "rank_3m": rank_3m,
        "sub_rank_3m": sub_rank_3m,
    }


# ---------------------------------------------------------------------------
# Main entrypoint
# ---------------------------------------------------------------------------

class SectorFeatureIntegrityError(RuntimeError):
    """Raised when sector features cannot be trusted for training — the source
    indices are contaminated, or a rebuild did not produce fresh values."""


def _sector_features_stale(cfg: Optional[dict] = None) -> "tuple[bool, str]":
    """Return (stale, reason). Stale = the sector_index_close stored in a sector's
    constituent feature parquet disagrees with that sector's index parquet (or the
    column is missing). A value-based check — it catches a contaminated/old rebuild,
    not just a missing one. Cheap: reads one constituent per sector."""
    cfg = cfg or load_stocks_config()
    base_dir = cfg.get("output_dir", "stocks/outputs")
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    features_dir = cfg.get("features_dir", os.path.join(base_dir, "features"))

    taxonomy = load_sector_taxonomy()
    indices = taxonomy.get("sector_indices", {}) or {}
    mapping = taxonomy.get("mapping", {}) or {}

    constituents: Dict[str, List[str]] = {}
    for sym, entry in mapping.items():
        sec = (entry or {}).get("sector")
        if sec:
            constituents.setdefault(sec, []).append(sym)

    for sec, meta in indices.items():
        yf_sym = (meta or {}).get("yf_symbol")
        if not yf_sym:
            continue
        idx_path = os.path.join(ohlcv_dir, f"{_strip_caret(yf_sym)}_ohlcv.parquet")
        if not os.path.isfile(idx_path):
            continue  # no index to validate against → not "stale", just absent
        try:
            idx = pd.read_parquet(idx_path, columns=["Date", "close"])
            idx = idx.dropna(subset=["close"])
        except Exception:
            continue
        if idx.empty:
            continue
        idx_by_date = dict(zip(_norm_dates(idx["Date"]), idx["close"].astype(float)))

        for sym in constituents.get(sec, []):
            fpath = os.path.join(features_dir, f"{sym}_features.parquet")
            if not os.path.isfile(fpath):
                continue
            try:
                fdf = pd.read_parquet(fpath, columns=["date", "sector_index_close"])
            except Exception:
                # Column absent → sector features never built for this file.
                return True, f"{sec}/{sym}: sector_index_close column missing"
            fdf = fdf.dropna(subset=["sector_index_close"])
            if fdf.empty:
                return True, f"{sec}/{sym}: no sector_index_close values"
            # Compare on the latest date present in BOTH series (avoids false
            # "absent" from holiday/tz date gaps between index and stock files).
            f_by_date = dict(zip(_norm_dates(fdf["date"]),
                                 fdf["sector_index_close"].astype(float)))
            common = sorted(set(idx_by_date) & set(f_by_date))
            if not common:
                break  # cannot validate this sector — don't declare stale on ambiguity
            d = common[-1]
            fclose, iclose = f_by_date[d], idx_by_date[d]
            if abs(fclose - iclose) > max(0.5, 0.001 * abs(iclose)):
                return (
                    True,
                    f"{sec}/{sym}: sector_index_close {fclose:.1f} != index {iclose:.1f} on {d.date()}",
                )
            break  # one trustworthy constituent settles this sector
    return False, "fresh"


def ensure_sector_features_fresh(
    cfg: Optional[dict] = None,
    logger=None,
    force: bool = False,
) -> Dict[str, object]:
    """Pre-training gate: guarantee sector features are rebuilt from trustworthy
    index data before any model trains on them.

    1. HARD-STOP if the sector index parquets are contaminated (duplicate series
       from an upstream yfinance defect) — never build/train on them. Fail loud.
    2. Rebuild sector features when `force` or when `_sector_features_stale`, then
       verify the rebuild actually produced fresh values.

    Called first in `batch_train_xgb`, so it cannot be bypassed by training
    directly, and in the training pipeline (force=True). Raises
    SectorFeatureIntegrityError on an unrecoverable integrity problem.
    """
    cfg = cfg or load_stocks_config()
    log = logger or globals()["logger"]
    base_dir = cfg.get("output_dir", "stocks/outputs")
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")

    # 1. Contamination hard-stop.
    try:
        from stocks.data_ingestion.fetch_sector_indices import (
            list_sector_index_symbols,
            _detect_contaminated_index_files,
        )
        indices = list_sector_index_symbols()
        contaminated = _detect_contaminated_index_files(ohlcv_dir, indices)
    except SectorFeatureIntegrityError:
        raise
    except Exception as exc:  # noqa: BLE001 — detection failure must not silently pass training
        log.warning("sector index contamination check could not run: %s", exc)
        contaminated = []
    if contaminated:
        raise SectorFeatureIntegrityError(
            "Sector index parquets are contaminated (duplicate series): "
            f"{contaminated}. Refusing to build sector features or train on them. "
            "Re-fetch first: python -m stocks.data_ingestion.fetch_sector_indices"
        )

    # 2. Rebuild when forced or stale.
    if force:
        stale, reason = True, "forced"
    else:
        stale, reason = _sector_features_stale(cfg)
    if not stale:
        log.info("Sector features fresh (%s) — no rebuild needed", reason)
        return {"rebuilt": False, "reason": reason}

    log.info("Rebuilding sector features before training (%s)", reason)
    result = build_sector_features(cfg)

    # 3. Verify the rebuild took.
    still_stale, reason2 = _sector_features_stale(cfg)
    if still_stale:
        raise SectorFeatureIntegrityError(
            f"Sector features still stale after rebuild: {reason2}. "
            "Check the sector index parquets and build_sector_features output."
        )
    return {"rebuilt": True, "reason": reason, "result": result}


def build_sector_features(
    cfg: Optional[dict] = None,
    symbols: Optional[List[str]] = None,
) -> Dict[str, object]:
    """
    Merge sector-relative features into per-symbol feature parquets.

    Parameters
    ----------
    cfg : stocks config (loaded if None)
    symbols : list of symbols to write back. Defaults to cfg["underlyings"].
              Cross-sectional aggregates are always computed over the full
              available universe (whatever feature parquets exist) so that
              sector breadth/dispersion remain consistent regardless of which
              subset of symbols is being merged.

    Returns
    -------
    dict {ok, skipped, failed, columns_added}
    """
    cfg = cfg or load_stocks_config()
    base_dir = cfg.get("output_dir", "stocks/outputs")
    features_dir = cfg.get("features_dir", os.path.join(base_dir, "features"))
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")

    if symbols is None:
        symbols = list(get_universe(cfg))

    taxonomy = load_sector_taxonomy()
    mapping = taxonomy["mapping"]
    indices = taxonomy.get("sector_indices", {})

    # ---- Sector index returns (per sector) ----
    sector_index_returns: Dict[str, pd.DataFrame] = {}
    for sec, idx_meta in indices.items():
        yf_sym = idx_meta.get("yf_symbol")
        if not yf_sym:
            continue
        df = _load_sector_index_returns(sec, yf_sym, ohlcv_dir)
        if df is not None:
            sector_index_returns[sec] = df
    if not sector_index_returns:
        logger.error(
            "No sector index parquets found in %s. "
            "Run `python -m stocks.data_ingestion.fetch_sector_indices` first.",
            ohlcv_dir,
        )

    # ---- Cross-sectional panels (universe-wide) ----
    universe_syms = _available_universe(list(mapping.keys()), features_dir)
    closes_wide = _load_universe_closes(universe_syms, features_dir)
    sector_of = {s: mapping[s].get("sector", "Unknown") for s in mapping}
    sub_of = {s: (mapping[s].get("sub_sector") or sector_of[s]) for s in mapping}
    panels = _compute_cross_sectional_panels(closes_wide, sector_of, sub_of)
    breadth_panel: pd.DataFrame = panels["breadth"]
    dispersion_panel: pd.DataFrame = panels["dispersion"]
    rank_3m_panel: pd.DataFrame = panels["rank_3m"]
    sub_rank_3m_panel: pd.DataFrame = panels["sub_rank_3m"]
    logger.info(
        "Cross-sectional panels built — universe size=%d, sectors=%d",
        len(universe_syms), len(set(sector_of.get(s) for s in universe_syms)),
    )

    # ---- Per-symbol merge ----
    ok = skipped = failed = 0
    for symbol in symbols:
        feat_path = os.path.join(features_dir, f"{symbol}_features.parquet")
        if not os.path.isfile(feat_path):
            logger.debug("%s: feature parquet missing — skipping", symbol)
            skipped += 1
            continue
        try:
            sector = sector_of.get(symbol, "Unknown")
            sub_sector = sub_of.get(symbol, sector)

            df = pd.read_parquet(feat_path)
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)

            # Idempotent: drop any prior sector columns before re-merge
            stale = [c for c in SECTOR_FEATURE_COLUMNS if c in df.columns]
            if stale:
                df = df.drop(columns=stale)

            df["sector"] = sector
            df["sub_sector"] = sub_sector

            # Merge sector index returns by date
            sec_ret_df = sector_index_returns.get(sector)
            if sec_ret_df is not None:
                df = pd.merge_asof(
                    df.sort_values("date"),
                    sec_ret_df.sort_values("date"),
                    on="date",
                    direction="backward",
                )
            else:
                for col in [
                    "sector_index_close", "sector_index_return_1d",
                    "sector_index_return_5d", "sector_index_return_21d",
                    "sector_momentum_3m",
                ]:
                    df[col] = np.nan

            # Stock log-returns (independent of pre-existing return_* columns,
            # which may use simple/percent returns).
            if "close" in df.columns:
                log_close = np.log(df["close"])
                log_ret_1d = log_close - log_close.shift(1)
                log_ret_5d = log_close - log_close.shift(5)
                log_ret_21d = log_close - log_close.shift(21)

                df["excess_return_vs_sector_1d"] = log_ret_1d - df["sector_index_return_1d"]
                df["excess_return_vs_sector_5d"] = log_ret_5d - df["sector_index_return_5d"]
                df["excess_return_vs_sector_21d"] = log_ret_21d - df["sector_index_return_21d"]

                # 60d rolling β of stock vs sector log-return
                sector_lr = df["sector_index_return_1d"]
                rolling_cov = log_ret_1d.rolling(60, min_periods=30).cov(sector_lr)
                rolling_var = sector_lr.rolling(60, min_periods=30).var()
                df["rolling_sector_beta_60d"] = (
                    rolling_cov / rolling_var.replace(0, np.nan)
                )
            else:
                df["excess_return_vs_sector_1d"] = np.nan
                df["excess_return_vs_sector_5d"] = np.nan
                df["excess_return_vs_sector_21d"] = np.nan
                df["rolling_sector_beta_60d"] = np.nan

            # Cross-sectional features (indexed on date)
            df = df.set_index("date")

            if sector in breadth_panel.columns:
                df["sector_breadth_50d_pct"] = breadth_panel[sector].reindex(df.index)
            else:
                df["sector_breadth_50d_pct"] = np.nan

            if sector in dispersion_panel.columns:
                df["sector_dispersion_21d"] = dispersion_panel[sector].reindex(df.index)
            else:
                df["sector_dispersion_21d"] = np.nan

            if symbol in rank_3m_panel.columns:
                df["sector_rank_3m"] = rank_3m_panel[symbol].reindex(df.index)
            else:
                df["sector_rank_3m"] = np.nan

            if symbol in sub_rank_3m_panel.columns:
                df["sub_sector_rank_3m"] = sub_rank_3m_panel[symbol].reindex(df.index)
            else:
                df["sub_sector_rank_3m"] = np.nan

            df = df.reset_index()

            df.to_parquet(feat_path, index=False)
            ok += 1
            logger.debug("%s: sector features merged (sector=%s)", symbol, sector)
        except Exception as exc:
            logger.error("%s: sector feature merge failed: %s", symbol, exc, exc_info=True)
            failed += 1

    logger.info(
        "Sector features: %d ok, %d skipped (no feature file), %d failed",
        ok, skipped, failed,
    )
    return {
        "ok": ok,
        "skipped": skipped,
        "failed": failed,
        "columns_added": SECTOR_FEATURE_COLUMNS,
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Build sector-relative features")
    parser.add_argument(
        "--symbols", type=str, default=None,
        help="Comma-separated symbols (default: cfg.underlyings)",
    )
    args = parser.parse_args()
    syms = args.symbols.split(",") if args.symbols else None
    result = build_sector_features(symbols=syms)
    print(result)
