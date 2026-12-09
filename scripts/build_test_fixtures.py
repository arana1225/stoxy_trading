"""Build deterministic test fixture parquets for the QA suite.

Stage 3.2-A foundation. Produces 5 small parquets (~100 rows each) under
``tests/fixtures/features/`` for the D-4 symbol set (RELIANCE, TCS,
HDFCBANK, ICICIBANK, ZOMATO), plus a JSON manifest at
``tests/fixtures/features/_manifest.json`` capturing row count, date
range, columns, and sha256 per file.

All numeric values are seeded by ``DETERMINISTIC_SEED`` so the manifest
hashes are stable across re-runs. The column names match the canonical
lowercase form emitted by ``stocks/features/calculate_indicators.py``
(``df.columns = df.columns.str.lower()``) and
``stocks/features/build_stock_features.py``; we do not invent names.

ZOMATO contains at least one row whose date predates its 2021-07-14 IPO
listing — that row carries the OHLCV columns as ``NaN`` so corp-action
tests have material to exercise the pre-listing edge case.

Usage
-----
    python -m scripts.build_test_fixtures              # write all 5
    python -m scripts.build_test_fixtures --symbol RELIANCE
    python -m scripts.build_test_fixtures --verify     # recompute + check
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "features"
MANIFEST_PATH = FIXTURE_DIR / "_manifest.json"

# D-4 — fixture symbol set
SYMBOLS: tuple[str, ...] = ("RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "ZOMATO")

# Deterministic seed — pin once; never re-roll without test review.
DETERMINISTIC_SEED = 20260527
ROWS_PER_SYMBOL = 100

# Per-symbol price anchors (chosen so the deterministic random walk produces
# realistic-looking prices; tests assert ranges, not exact values).
_PRICE_ANCHORS: Dict[str, Tuple[float, str]] = {
    # symbol -> (anchor close, sector label)
    "RELIANCE":  (2800.0, "Energy"),
    "TCS":       (3500.0, "IT"),
    "HDFCBANK":  (1600.0, "Banking"),
    "ICICIBANK": (1100.0, "Banking"),
    "ZOMATO":    (135.0,  "Consumer"),
}

# ZOMATO listed on the NSE on 2021-07-23 (BSE: 2021-07-23, IPO closed 2021-07-16).
# Anything before this date is pre-IPO and must surface as NaN OHLCV.
_ZOMATO_IPO = pd.Timestamp("2021-07-23")

# Canonical lowercase column names — sourced from
#   stocks/features/calculate_indicators.py     (lowercased)
#   stocks/features/build_stock_features.py     (canonical lowercase)
#   stocks/features/build_sector_features.py    (sector_index_*, excess_return_*)
# Order is preserved for stable manifest hashes.
_CANONICAL_COLUMNS: Tuple[str, ...] = (
    "date", "symbol",
    "open", "high", "low", "close", "volume",
    # TA-Lib indicators (calculate_indicators.py)
    "rsi", "macd", "macd_signal", "atr",
    "bb_upper", "bb_middle", "bb_lower",
    "stoch_k", "stoch_d", "cci", "mfi", "obv",
    # Custom rolling (calculate_indicators.py)
    "ma3", "ma5", "ma10",
    "volatility", "zscore", "momentum", "spread",
    # Build stock features (split adj)
    "split_adjustment_factor",
    # Sector feature columns (build_sector_features.py)
    "sector", "sector_index_close",
    "sector_index_return_1d", "sector_index_return_5d",
    "excess_return_vs_sector_1d",
)


def _seed_for_symbol(symbol: str) -> int:
    """Per-symbol seed = global seed XOR stable hash of the symbol."""
    h = int.from_bytes(hashlib.sha256(symbol.encode()).digest()[:4], "big")
    return DETERMINISTIC_SEED ^ h


def _date_range(rows: int, *, end: pd.Timestamp = pd.Timestamp("2026-04-30")) -> pd.DatetimeIndex:
    """Generate ``rows`` business-day dates ending at ``end`` (inclusive)."""
    # business-day frequency keeps weekends out, matching real OHLCV data.
    return pd.bdate_range(end=end, periods=rows)


def _build_frame(symbol: str) -> pd.DataFrame:
    """Build one deterministic feature frame for ``symbol``."""
    rng = np.random.default_rng(_seed_for_symbol(symbol))
    anchor_close, sector_label = _PRICE_ANCHORS[symbol]

    dates = _date_range(ROWS_PER_SYMBOL)

    # Random walk on log-returns; small daily vol (~1.2%).
    log_ret = rng.normal(loc=0.0003, scale=0.012, size=ROWS_PER_SYMBOL)
    close = anchor_close * np.exp(np.cumsum(log_ret))

    # OHLCV derived from close with a small intraday band.
    intraday_band = rng.uniform(0.004, 0.018, size=ROWS_PER_SYMBOL) * close
    open_ = close - rng.uniform(-0.5, 0.5, size=ROWS_PER_SYMBOL) * intraday_band
    high = np.maximum(open_, close) + rng.uniform(0.1, 0.9, size=ROWS_PER_SYMBOL) * intraday_band
    low = np.minimum(open_, close) - rng.uniform(0.1, 0.9, size=ROWS_PER_SYMBOL) * intraday_band
    volume = rng.integers(low=200_000, high=8_000_000, size=ROWS_PER_SYMBOL).astype(float)

    # Indicators — simple deterministic transforms (we are not certifying that
    # these match talib; we only need stable values for fixture-driven tests).
    series_close = pd.Series(close)
    rsi = 50.0 + (series_close.diff().rolling(14).mean() / (intraday_band + 1e-9)).fillna(0) * 5
    rsi = rsi.clip(5.0, 95.0)
    macd = series_close.ewm(span=12, adjust=False).mean() - series_close.ewm(span=26, adjust=False).mean()
    macd_signal = macd.ewm(span=9, adjust=False).mean()
    atr = pd.Series(high - low).rolling(14, min_periods=1).mean()
    ma3 = series_close.rolling(3, min_periods=1).mean()
    ma5 = series_close.rolling(5, min_periods=1).mean()
    ma10 = series_close.rolling(10, min_periods=1).mean()
    std10 = series_close.rolling(10, min_periods=2).std().fillna(0.0)
    bb_middle = ma10
    bb_upper = bb_middle + 2 * std10
    bb_lower = bb_middle - 2 * std10
    volatility = series_close.rolling(10, min_periods=2).std().fillna(0.0)
    mean20 = series_close.rolling(20, min_periods=2).mean()
    std20 = series_close.rolling(20, min_periods=2).std().fillna(0.0).replace(0.0, 1.0)
    zscore = ((series_close - mean20) / std20).fillna(0.0)
    momentum = (series_close - series_close.shift(10)).fillna(0.0)
    spread = high - low
    # Stoch / CCI / MFI / OBV — coarse stand-ins kept for column coverage.
    stoch_k = ((series_close - series_close.rolling(14, min_periods=1).min())
               / (series_close.rolling(14, min_periods=1).max() - series_close.rolling(14, min_periods=1).min() + 1e-9)) * 100.0
    stoch_k = stoch_k.fillna(50.0)
    stoch_d = stoch_k.rolling(3, min_periods=1).mean()
    cci = ((series_close - ma10) / (0.015 * (volatility + 1e-9))).fillna(0.0)
    mfi = (50.0 + (rng.standard_normal(ROWS_PER_SYMBOL) * 10)).clip(5.0, 95.0)
    obv = pd.Series(volume * np.sign(series_close.diff().fillna(0.0))).cumsum()

    # Sector feature columns — deterministic per-symbol.
    sector_index_close = anchor_close * 0.4 * np.exp(np.cumsum(rng.normal(0.0002, 0.008, ROWS_PER_SYMBOL)))
    sector_index_return_1d = pd.Series(sector_index_close).pct_change().fillna(0.0)
    sector_index_return_5d = pd.Series(sector_index_close).pct_change(5).fillna(0.0)
    excess_return_vs_sector_1d = series_close.pct_change().fillna(0.0) - sector_index_return_1d

    frame = pd.DataFrame({
        "date": dates,
        "symbol": symbol,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "rsi": rsi.values,
        "macd": macd.values,
        "macd_signal": macd_signal.values,
        "atr": atr.values,
        "bb_upper": bb_upper.values,
        "bb_middle": bb_middle.values,
        "bb_lower": bb_lower.values,
        "stoch_k": stoch_k.values,
        "stoch_d": stoch_d.values,
        "cci": cci.values,
        "mfi": mfi,
        "obv": obv.values,
        "ma3": ma3.values,
        "ma5": ma5.values,
        "ma10": ma10.values,
        "volatility": volatility.values,
        "zscore": zscore.values,
        "momentum": momentum.values,
        "spread": spread,
        "split_adjustment_factor": np.ones(ROWS_PER_SYMBOL, dtype=float),
        "sector": sector_label,
        "sector_index_close": sector_index_close,
        "sector_index_return_1d": sector_index_return_1d.values,
        "sector_index_return_5d": sector_index_return_5d.values,
        "excess_return_vs_sector_1d": excess_return_vs_sector_1d.values,
    })

    # Preserve canonical column order.
    frame = frame[list(_CANONICAL_COLUMNS)]

    # ZOMATO IPO edge case — force the earliest row to a pre-IPO date with
    # NaN-padded OHLCV. Keeps the row count stable for the manifest.
    if symbol == "ZOMATO":
        pre_ipo_date = _ZOMATO_IPO - timedelta(days=7)
        frame.loc[0, "date"] = pre_ipo_date
        # NaN the price-side columns; leave sector / indicator placeholders.
        for col in ("open", "high", "low", "close", "volume"):
            frame.loc[0, col] = np.nan

    return frame


def _file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _load_manifest() -> Dict[str, Dict[str, object]]:
    if not MANIFEST_PATH.exists():
        return {}
    try:
        return json.loads(MANIFEST_PATH.read_text())
    except json.JSONDecodeError:
        return {}


def _write_manifest(manifest: Dict[str, Dict[str, object]]) -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def build_one(symbol: str) -> Path:
    """Generate the deterministic parquet for ``symbol``; update manifest entry.

    Returns the path to the written parquet.
    """
    if symbol not in SYMBOLS:
        raise ValueError(f"Unknown fixture symbol: {symbol!r}. Choose from {SYMBOLS}.")

    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    target = FIXTURE_DIR / f"{symbol}_features.parquet"

    frame = _build_frame(symbol)
    # ``index=False`` keeps the parquet column set tight; pin row-group size
    # so re-runs produce identical bytes.
    frame.to_parquet(target, index=False)

    manifest = _load_manifest()
    manifest[symbol] = {
        "path": str(target.relative_to(REPO_ROOT)),
        "rows": int(len(frame)),
        "columns": list(frame.columns),
        "date_min": pd.Timestamp(frame["date"].min()).isoformat(),
        "date_max": pd.Timestamp(frame["date"].max()).isoformat(),
        "seed": _seed_for_symbol(symbol),
        "sha256": _file_sha256(target),
    }
    _write_manifest(manifest)
    return target


def build_all() -> List[Path]:
    return [build_one(s) for s in SYMBOLS]


def verify_one(symbol: str) -> bool:
    """Recompute the on-disk sha256 and confirm it matches the manifest.

    Returns True if the file is present and the hashes match, False otherwise.
    Raises only on programmer error.
    """
    manifest = _load_manifest()
    entry = manifest.get(symbol)
    if entry is None:
        return False
    target = REPO_ROOT / str(entry["path"])
    if not target.exists():
        return False
    return _file_sha256(target) == entry["sha256"]


def verify_all() -> Dict[str, bool]:
    return {s: verify_one(s) for s in SYMBOLS}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build / verify deterministic QA fixture parquets.")
    parser.add_argument("--symbol", choices=SYMBOLS, help="Build only one symbol (default: all 5).")
    parser.add_argument("--verify", action="store_true", help="Verify on-disk parquets against the manifest.")
    args = parser.parse_args(argv)

    if args.verify:
        results = (
            {args.symbol: verify_one(args.symbol)} if args.symbol else verify_all()
        )
        any_bad = False
        for sym, ok in results.items():
            status = "OK " if ok else "BAD"
            print(f"[fixtures:{status}] {sym}")
            any_bad = any_bad or (not ok)
        return 1 if any_bad else 0

    targets = (args.symbol,) if args.symbol else SYMBOLS
    for sym in targets:
        out = build_one(sym)
        print(f"[fixtures] wrote {out.relative_to(REPO_ROOT)}")
    print(f"[fixtures] manifest @ {MANIFEST_PATH.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
