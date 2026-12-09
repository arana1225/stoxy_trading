"""Fetch fresh NIFTY 50 index OHLCV → the benchmark parquet used by XIRR + Performance.

Why this exists: the shipped ``data/ohlcv/NIFTY50_ohlcv.parquet`` was mislabeled Infosys
(INFY.NS) data (close 360–2000, not the NIFTY ~24k level) with an unparseable date column,
so ``price_loader.load_nifty_closes()`` returned nothing → the XIRR benchmark and the
Performance chart had no index to compare against. This pulls the real ``^NSEI`` series
(the same ticker the risk decomposer's beta already uses) and writes it in the flat,
lowercase ``date/open/high/low/close/volume`` schema every NIFTY consumer reads.

Usage:
    python -m scripts.fetch_nifty_benchmark                 # ^NSEI → data/ohlcv/NIFTY50_ohlcv.parquet
    python -m scripts.fetch_nifty_benchmark --period 15y
    python -m scripts.fetch_nifty_benchmark --dry-run       # fetch + report, don't write
"""
from __future__ import annotations

import argparse
import logging
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

logger = logging.getLogger("stoxy.fetch_nifty_benchmark")

_REPO_ROOT = Path(__file__).parent.parent
_DEFAULT_TICKER = "^NSEI"  # Yahoo Finance symbol for NIFTY 50 (matches portfolio_decomposer)
_DEFAULT_OUT = _REPO_ROOT / "data" / "ohlcv" / "NIFTY50_ohlcv.parquet"
_KEEP = ["date", "open", "high", "low", "close", "volume"]


def _flatten_col(c) -> str:
    """yfinance returns MultiIndex columns like ('Close','^NSEI'); flatten to the field
    name ('close'). A plain ('Date','') → 'date'."""
    if isinstance(c, tuple):
        return (c[0] or c[1]).strip().lower()
    return str(c).strip().lower()


def fetch_nifty_ohlcv(ticker: str = _DEFAULT_TICKER, period: str = "max") -> pd.DataFrame:
    """Return a clean flat OHLCV DataFrame (lowercase cols, tz-naive normalized dates).

    Raises RuntimeError if the download is empty or missing a usable close, so a bad
    fetch never silently overwrites good data.
    """
    import yfinance as yf

    raw = yf.download(ticker, period=period, auto_adjust=True, progress=False)
    if raw is None or raw.empty:
        raise RuntimeError(f"yfinance returned no data for {ticker} (period={period})")

    df = raw.reset_index()
    df.columns = [_flatten_col(c) for c in df.columns]

    # The reset index becomes 'date' or 'datetime' depending on yfinance version.
    date_col = next((c for c in ("date", "datetime", "index") if c in df.columns), df.columns[0])
    df = df.rename(columns={date_col: "date"})
    if "close" not in df.columns:
        raise RuntimeError(f"no close column after normalize; got {list(df.columns)}")

    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.tz_localize(None).dt.normalize()
    keep = [c for c in _KEEP if c in df.columns]
    out = (
        df[keep]
        .dropna(subset=["date", "close"])
        .sort_values("date")
        .drop_duplicates(subset=["date"], keep="last")
        .reset_index(drop=True)
    )
    if out.empty:
        raise RuntimeError(f"{ticker}: no rows left after cleaning")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch NIFTY 50 (^NSEI) benchmark OHLCV.")
    ap.add_argument("--ticker", default=_DEFAULT_TICKER)
    ap.add_argument("--period", default="max", help="yfinance period (max, 15y, 10y, …)")
    ap.add_argument("--out", default=str(_DEFAULT_OUT))
    ap.add_argument("--dry-run", action="store_true", help="fetch + report, do not write")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    out_path = Path(args.out)

    df = fetch_nifty_ohlcv(args.ticker, args.period)
    lo, hi = float(df["close"].min()), float(df["close"].max())
    logger.info(
        "fetched %s: %d rows | %s → %s | close %.1f–%.1f (NIFTY 50 should be ~15k–26k)",
        args.ticker, len(df), df["date"].iloc[0].date(), df["date"].iloc[-1].date(), lo, hi,
    )
    # Sanity guard: NIFTY 50 trades in the tens of thousands. If the max close is < 5000
    # we almost certainly fetched the wrong series (the exact mislabel this script repairs).
    if hi < 5000:
        raise RuntimeError(f"refusing to write: max close {hi:.1f} is not a NIFTY-50-level series")

    if args.dry_run:
        logger.info("--dry-run: not writing %s", out_path)
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = out_path.with_suffix(f".parquet.bak-{stamp}")
        shutil.copy2(out_path, backup)
        logger.info("backed up existing file → %s", backup.name)

    df.to_parquet(out_path, index=False)
    logger.info("wrote %s (%d rows)", out_path, len(df))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
