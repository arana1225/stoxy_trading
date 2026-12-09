#!/usr/bin/env python3
"""
Fetch NIFTY sectoral index OHLCV via yfinance.

Mirrors stocks/data_ingestion/fetch_stocks_ohlcv.py schema so downstream
consumers (build_sector_features, sector_rotation strategy, /sectors API)
can read sector indices the same way they read stock OHLCV.

Output: {output_dir}/ohlcv_raw/{INDEX_KEY}_ohlcv.parquet
Schema: Date (datetime64), open, high, low, close, volume, Ticker

INDEX_KEY is the yfinance ticker with the caret stripped, e.g.
  ^CNXIT     -> CNXIT_ohlcv.parquet
  ^NSEBANK   -> NSEBANK_ohlcv.parquet
  ^CNXPHARMA -> CNXPHARMA_ohlcv.parquet

The sector -> yfinance symbol map lives in stocks/config/sector_map.yaml
under `sector_indices`.

Zerodha is not used here: NIFTY sectoral indices are not consistently
exposed via the Kite Connect historical endpoint, while yfinance covers
all 11 sectoral indices reliably (same source used by
services/risk/portfolio_decomposer for ^NSEI).
"""

import os
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import pandas as pd

from core.config import load_stocks_config
from core.sector_taxonomy import list_sector_index_symbols

logger = logging.getLogger("stocks.fetch_sector_indices")


# ~5 years of history is enough to cover the existing stock feature
# parquets (which start around 2020-09). Used only on first-time fetch;
# subsequent runs are incremental from the last date in the parquet.
DEFAULT_HISTORY_START = "2020-01-01"


# An index moving >25% in one session is a data error, not a market move (NSE
# index circuit breakers halt well before that). yfinance's threaded download
# occasionally cross-contaminates a ticker with another index's value (e.g.
# CNXENERGY and CNXMETAL both wrote 12881.5 on 2026-06-16), producing ~4x spikes
# / ~50% crashes. Reject such bars before they are persisted so they can never
# poison sector returns / features. Tunable via STOXY_INDEX_MAX_DAILY_MOVE.
MAX_INDEX_DAILY_MOVE = float(os.getenv("STOXY_INDEX_MAX_DAILY_MOVE", "0.25"))


_MAX_DROP_ITERS = 50


def _drop_implausible_bars(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Drop rows whose close implies an impossible single-day move. Returns
    (clean_df, n_dropped). Operates on a Date-sorted frame.

    ITERATIVE: a single pass only removes the first bar of a sustained level
    shift; a 2+ bar shift to a new level leaves a discontinuity (the second bad
    bar's move relative to the first is small). We re-evaluate after each drop
    until no retained consecutive pair breaches the daily cap, peeling the whole
    corrupt segment. Real index bars never breach 25%/day, so a clean series
    iterates zero times. Mirrors sector_service._sanitize_index_close."""
    if df is None or len(df) < 2 or "close" not in df.columns:
        return df, 0
    work = df.sort_values("Date")
    total = 0
    for _ in range(_MAX_DROP_ITERS):
        bad = work["close"].astype(float).pct_change().abs() > MAX_INDEX_DAILY_MOVE
        n = int(bad.sum())
        if n == 0:
            break
        work = work.loc[work.index[~bad.values]]
        total += n
        if len(work) < 2:
            break
    return work, total


def _index_file_key(yf_symbol: str) -> str:
    """`^CNXIT` -> `CNXIT`. Filesystem-safe form for parquet filenames."""
    return yf_symbol.lstrip("^")


def _fetch_one(yf_symbol: str, start: str, end: str) -> Optional[pd.DataFrame]:
    """
    Download daily OHLCV from yfinance for one index.
    Returns a DataFrame with columns [Date, open, high, low, close, volume]
    or None on failure / empty result.
    """
    try:
        import yfinance as yf
    except Exception as exc:
        logger.error("yfinance not installed: %s", exc)
        return None

    try:
        data = yf.download(
            yf_symbol,
            start=start,
            end=end,
            progress=False,
            auto_adjust=True,
            interval="1d",
        )
    except Exception as exc:
        logger.error("yfinance download failed for %s: %s", yf_symbol, exc, exc_info=True)
        return None

    if data is None or data.empty:
        return None

    # yfinance can return a MultiIndex column for a single ticker in newer versions
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = [c[0] for c in data.columns]

    df = data.reset_index()
    rename_map = {
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume",
    }
    df = df.rename(columns=rename_map)
    keep = [c for c in ["Date", "open", "high", "low", "close", "volume"] if c in df.columns]
    df = df[keep]
    df["Date"] = pd.to_datetime(df["Date"])
    return df


def fetch_and_append_sector_index(
    sector: str,
    yf_symbol: str,
    start_date: str,
    end_date: str,
    output_dir: str,
) -> Dict:
    """
    Incremental fetch for one sector index. Mirrors fetch_and_append()
    in fetch_stocks_ohlcv.py: re-uses last_date in the existing parquet.
    """
    result = {
        "sector": sector,
        "yf_symbol": yf_symbol,
        "status": "unknown",
        "rows_added": 0,
        "total_rows": None,
        "last_date": None,
        "error": None,
    }

    try:
        file_key = _index_file_key(yf_symbol)
        filepath = os.path.join(output_dir, f"{file_key}_ohlcv.parquet")

        if os.path.exists(filepath):
            df_existing = pd.read_parquet(filepath)
            df_existing["Date"] = pd.to_datetime(df_existing["Date"])
            last_date = df_existing["Date"].max().date()
            start_fetch = last_date + timedelta(days=1)
        else:
            df_existing = None
            start_fetch = datetime.strptime(start_date, "%Y-%m-%d").date()

        end_fetch = datetime.strptime(end_date, "%Y-%m-%d").date()

        if start_fetch > end_fetch:
            logger.info("%s: already up-to-date", yf_symbol)
            result["status"] = "up_to_date"
            result["last_date"] = str(start_fetch - timedelta(days=1))
            result["total_rows"] = len(df_existing) if df_existing is not None else 0
            return result

        logger.info(
            "%s (%s): fetching %s -> %s",
            yf_symbol, sector, start_fetch, end_fetch,
        )

        # yfinance treats `end` as exclusive — add a day so end_fetch is included.
        df_new = _fetch_one(
            yf_symbol,
            start_fetch.strftime("%Y-%m-%d"),
            (end_fetch + timedelta(days=1)).strftime("%Y-%m-%d"),
        )

        if df_new is None or df_new.empty:
            logger.warning("%s: no new candles", yf_symbol)
            result["status"] = "no_new_candles"
            result["total_rows"] = len(df_existing) if df_existing is not None else 0
            return result

        df_new["Ticker"] = file_key

        if df_existing is not None:
            before = len(df_existing)
            df_all = pd.concat([df_existing, df_new], ignore_index=True)
            df_all = df_all.drop_duplicates(subset=["Date"]).sort_values("Date")
            df_all, dropped = _drop_implausible_bars(df_all)
            if dropped:
                logger.warning("%s: rejected %d implausible bar(s) before write", yf_symbol, dropped)
            after = len(df_all)
            df_all.to_parquet(filepath, index=False)
            logger.info("%s: appended %d rows | total=%d", yf_symbol, after - before, after)
            result["status"] = "appended"
            result["rows_added"] = max(after - before, 0)
            result["total_rows"] = after
            result["last_date"] = str(df_all["Date"].max().date())
        else:
            df_new = df_new.sort_values("Date")
            df_new, dropped = _drop_implausible_bars(df_new)
            if dropped:
                logger.warning("%s: rejected %d implausible bar(s) before write", yf_symbol, dropped)
            df_new.to_parquet(filepath, index=False)
            logger.info("%s: created dataset | rows=%d", yf_symbol, len(df_new))
            result["status"] = "created"
            result["rows_added"] = len(df_new)
            result["total_rows"] = len(df_new)
            result["last_date"] = str(df_new["Date"].max().date())

        return result

    except Exception as exc:
        logger.error("%s: ingestion failed -> %s", yf_symbol, exc, exc_info=True)
        result["status"] = "failed"
        result["error"] = str(exc)
        return result


def batch_fetch_sector_indices(cfg: Optional[dict] = None) -> Dict:
    """
    Fetch OHLCV for all NIFTY sectoral indices defined in
    stocks/config/sector_map.yaml `sector_indices`.

    Returns dict {results: [...], summary: {...}}.

    Honors `cfg.date_range.from` if set; otherwise uses DEFAULT_HISTORY_START
    so first-time fetch lines up with stock OHLCV history.
    """
    cfg = cfg or load_stocks_config()

    indices = list_sector_index_symbols()
    if not indices:
        raise RuntimeError("No sector indices defined in sector_map.yaml")

    date_cfg = cfg.get("date_range", {}) or {}
    cfg_start = date_cfg.get("from")
    # On first-time fetch we want long history; cfg.date_range.from is meant
    # for incremental stock fetches and is often very recent.
    start_date = cfg_start if (cfg_start and cfg_start < DEFAULT_HISTORY_START) else DEFAULT_HISTORY_START
    end_date = date_cfg.get("to") or datetime.now().strftime("%Y-%m-%d")

    logger.info("Sector index ingestion window: %s -> %s", start_date, end_date)

    base_dir = cfg["output_dir"]
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    os.makedirs(ohlcv_dir, exist_ok=True)

    # Sequential, NOT threaded: yfinance's threaded download cross-contaminates
    # tickers (one index's bar written under another's symbol), which is what
    # produced the 2026-06-02 and 2026-06-16 sectoral-index corruption. Fetch one
    # index at a time. _drop_implausible_bars is still a backstop in the writer.
    results: List[Dict] = []
    for sector, yf_symbol in indices.items():
        try:
            results.append(
                fetch_and_append_sector_index(sector, yf_symbol, start_date, end_date, ohlcv_dir)
            )
        except Exception as exc:
            logger.error("%s: unhandled error -> %s", yf_symbol, exc, exc_info=True)
            results.append({
                "sector": sector,
                "yf_symbol": yf_symbol,
                "status": "failed",
                "rows_added": 0,
                "total_rows": None,
                "last_date": None,
                "error": str(exc),
            })

    # Post-fetch contamination assertion: yfinance sometimes returns one index's
    # series under another ticker (a wrong-index fetch is a PLAUSIBLE-looking but
    # wrong series no daily-move filter can catch). Detect duplicate close series
    # across the written files and FAIL LOUD — better a screaming log + flagged
    # status than silently serving the wrong sector. (Read-time guard in
    # sector_service suppresses these too, so users are never exposed.)
    contaminated = _detect_contaminated_index_files(ohlcv_dir, indices)

    summary = {
        "total": len(results),
        "created": sum(r.get("status") == "created" for r in results),
        "appended": sum(r.get("status") == "appended" for r in results),
        "up_to_date": sum(r.get("status") == "up_to_date" for r in results),
        "no_new_candles": sum(r.get("status") == "no_new_candles" for r in results),
        "failed": sum(r.get("status") == "failed" for r in results),
        "contaminated": sorted({k for pair in contaminated for k in pair}),
    }
    if contaminated:
        logger.error(
            "SECTOR INDEX CONTAMINATION DETECTED — duplicate series across %s. "
            "One index was fetched with another's data. Do NOT trust these until "
            "re-fetched: %s",
            contaminated, summary["contaminated"],
        )
    logger.info("Sector index refresh summary: %s", summary)
    return {"results": results, "summary": summary, "contaminated": contaminated}


def _detect_contaminated_index_files(
    ohlcv_dir: str, indices: Dict[str, str]
) -> List[tuple]:
    """Return [(keyA, keyB, overlap), ...] for index files that share >90% of
    their (rounded) close values — i.e. one is a copy of the other. Lag-invariant
    (compares value sets), so a shifted copy is still caught. Read-only."""
    import numpy as np

    sets: Dict[str, frozenset] = {}
    for _sector, yf_symbol in indices.items():
        key = _index_file_key(yf_symbol)
        path = os.path.join(ohlcv_dir, f"{key}_ohlcv.parquet")
        if not os.path.isfile(path):
            continue
        try:
            s = pd.to_numeric(
                pd.read_parquet(path, columns=["close"])["close"], errors="coerce"
            ).dropna()
        except Exception:
            continue
        if len(s) >= 30:
            sets[key] = frozenset(np.round(s.to_numpy(), 1).tolist())

    keys = list(sets.keys())
    out: List[tuple] = []
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = sets[keys[i]], sets[keys[j]]
            denom = min(len(a), len(b))
            if denom and len(a & b) / denom > 0.90:
                out.append((keys[i], keys[j], round(len(a & b) / denom, 3)))
    return out


def load_sector_index_ohlcv(sector: str, cfg: Optional[dict] = None) -> Optional[pd.DataFrame]:
    """
    Convenience reader: returns sector index OHLCV DataFrame or None if
    the parquet doesn't exist. Used by build_sector_features and
    sector_rotation strategy.
    """
    from core.sector_taxonomy import get_sector_index_symbol

    yf_symbol = get_sector_index_symbol(sector)
    if not yf_symbol:
        return None

    cfg = cfg or load_stocks_config()
    file_key = _index_file_key(yf_symbol)
    path = os.path.join(cfg["output_dir"], "ohlcv_raw", f"{file_key}_ohlcv.parquet")
    if not os.path.isfile(path):
        return None

    try:
        df = pd.read_parquet(path)
        df["Date"] = pd.to_datetime(df["Date"])
        return df.sort_values("Date").reset_index(drop=True)
    except Exception as exc:
        logger.warning("Failed to read sector index %s at %s: %s", sector, path, exc)
        return None


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    batch_fetch_sector_indices()
