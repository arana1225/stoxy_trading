"""
One-off full data refresh (everything now), efficient single-rebuild path.

NOT the per-symbol heal (which rebuilds all features per symbol = O(N^2)).
Reuses the trusted batch fetchers + a single feature rebuild, then validates.

Steps:
  1. Force full re-fetch of the 14 KNOWN-CORRUPT symbols (delete ohlcv_raw so the
     fetchers pull a fresh, internally-consistent series instead of re-seaming).
  2. batch_fetch_ohlcv      — Zerodha stocks (full-fetch the deleted, incremental rest).
  3. batch_fetch_sector_indices — yfinance indices (full batch, dedup-safe).
  4. batch_fetch_corp_actions   — refresh splits/dividends.
  5. build_stock_features(splits_df) — ONE rebuild over the whole universe.
  6. run_integrity_check(apply=False) — validate + write review file.

Does NOT retrain any model (explicit user decision).
"""
from __future__ import annotations

import os
import sys
import logging
from pathlib import Path

import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("stoxy.oneoff_refresh")

CORRUPT = [
    "KOTAKBANK", "HDFCBANK", "NESTLEIND", "INDUSINDBK",          # stocks (Zerodha)
    "CNXAUTO", "CNXENERGY", "CNXFMCG", "CNXINFRA", "CNXIT",      # indices (yfinance)
    "CNXMEDIA", "CNXMETAL", "CNXPHARMA", "CNXREALTY", "NSEBANK",
]


def main() -> int:
    from core.config import load_stocks_config
    cfg = load_stocks_config()
    base = cfg["output_dir"]
    ohlcv_dir = os.path.join(base, "ohlcv_raw")

    # 1 — force full re-fetch of corrupt symbols: delete their stored OHLCV
    for sym in CORRUPT:
        f = os.path.join(ohlcv_dir, f"{sym}_ohlcv.parquet")
        if os.path.exists(f):
            os.remove(f)
            log.info("deleted (force full re-fetch): %s", sym)

    # 2 — stocks via Zerodha
    try:
        from stocks.data_ingestion.fetch_stocks_ohlcv import batch_fetch_ohlcv
        r = batch_fetch_ohlcv(cfg)
        log.info("batch_fetch_ohlcv done: %s", (r or {}).get("summary", r) if isinstance(r, dict) else "ok")
    except Exception as exc:
        log.error("batch_fetch_ohlcv FAILED: %s", exc)

    # 3 — sector indices via yfinance (full batch, dedup-safe)
    try:
        from stocks.data_ingestion.fetch_sector_indices import batch_fetch_sector_indices
        r = batch_fetch_sector_indices(cfg)
        log.info("batch_fetch_sector_indices done: %s", (r or {}).get("summary", "ok") if isinstance(r, dict) else "ok")
    except Exception as exc:
        log.error("batch_fetch_sector_indices FAILED: %s", exc)

    # 4 — corporate actions
    try:
        from stocks.data_ingestion.fetch_corporate_actions import batch_fetch_corp_actions
        batch_fetch_corp_actions(cfg)
        log.info("batch_fetch_corp_actions done")
    except Exception as exc:
        log.error("batch_fetch_corp_actions FAILED: %s", exc)

    # 5 — single feature rebuild (assemble combined splits_df like the training pipeline)
    try:
        from stocks.features.build_stock_features import build_stock_features
        splits_dir = os.path.join(base, "corporate_actions", "splits")
        split_files = [os.path.join(splits_dir, f) for f in os.listdir(splits_dir) if f.endswith(".parquet")] if os.path.isdir(splits_dir) else []
        if split_files:
            splits_df = pd.concat([pd.read_parquet(f) for f in split_files], ignore_index=True)
            log.info("loaded %d split files for adjustment", len(split_files))
        else:
            splits_df = pd.DataFrame()
            log.info("no split files; building without split adjustment")
        build_stock_features(splits_df=splits_df)
        log.info("build_stock_features done (single rebuild)")
    except Exception as exc:
        log.error("build_stock_features FAILED: %s", exc)
        return 1

    # 6 — validate
    try:
        from pipelines.data_integrity import run_integrity_check
        out = run_integrity_check(apply=False)
        log.info("POST-REFRESH integrity summary: %s", out["summary"])
        from collections import Counter
        kinds = Counter(a["kind"] for a in out["anomalies"])
        log.info("POST-REFRESH anomaly kinds: %s", dict(kinds))
        flagged = {}
        for a in out["anomalies"]:
            flagged.setdefault(a["symbol"], set()).add(a["kind"])
        corrupt_left = sorted([s for s, k in flagged.items() if k - {"stale"}])
        log.info("POST-REFRESH corrupt (non-stale) remaining: %d -> %s", len(corrupt_left), corrupt_left)
    except Exception as exc:
        log.error("post-refresh validation FAILED: %s", exc)
        return 1

    log.info("=== ONE-OFF FULL REFRESH COMPLETE ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
