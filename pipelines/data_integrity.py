# pipelines/data_integrity.py
"""
Data-integrity orchestrator + CLI.

Check only (default):  python -m pipelines.data_integrity
Heal confirmed issues: python -m pipelines.data_integrity --apply
Subset:                python -m pipelines.data_integrity --symbols KOTAKBANK,CNXMEDIA

Writes config/data_integrity_review.json. Exit 1 if anything remains flagged.
"""
from __future__ import annotations

import argparse
import glob
import json
import logging
import os
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

from core.config import load_stocks_config
from stocks.data_validation.integrity_checks import resolve_asset_class, scan_symbol
from stocks.data_validation.heal import heal_symbol

logger = logging.getLogger("stoxy.data_integrity")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

_REVIEW_FILE = Path("config/data_integrity_review.json")


def _iter_universe(cfg: dict):
    features_dir = os.path.join(cfg["output_dir"], "features")
    underlyings = set(cfg.get("underlyings", []))
    for fpath in sorted(glob.glob(os.path.join(features_dir, "*_features.parquet"))):
        sym = os.path.basename(fpath).replace("_features.parquet", "")
        # Skip non-stock auxiliary files (e.g., macro_features.parquet) that
        # share the same directory but are not part of the stock universe.
        if underlyings and sym not in underlyings:
            continue
        yield sym, resolve_asset_class(sym, cfg)


def _scan_one(symbol: str, asset_class: str, cfg: dict) -> list:
    fpath = os.path.join(cfg["output_dir"], "features", f"{symbol}_features.parquet")
    if not os.path.exists(fpath):
        return []
    df = pd.read_parquet(fpath)
    ca = os.path.join(cfg["output_dir"], "corporate_actions", "splits", f"{symbol}_splits.parquet")
    corp = pd.read_parquet(ca) if os.path.exists(ca) else None
    return scan_symbol(symbol, df, corp, asset_class=asset_class, nse_today=date.today(), cfg=cfg)


def run_integrity_check(apply: bool = False, symbols: Optional[list] = None, cfg: Optional[dict] = None) -> dict:
    cfg = cfg or load_stocks_config()
    run_at = datetime.now(timezone.utc).isoformat()
    universe = [(s, resolve_asset_class(s, cfg)) for s in symbols] if symbols else list(_iter_universe(cfg))

    all_anoms, heal_results = [], []
    flagged_syms = set()
    for sym, ac in universe:
        anoms = _scan_one(sym, ac, cfg)
        if anoms:
            flagged_syms.add(sym)
            all_anoms.extend(anoms)

    if apply:
        for sym, ac in universe:
            syms_anoms = [a for a in all_anoms if a.symbol == sym and a.suggested_action == "refetch"]
            if syms_anoms:
                heal_results.append(heal_symbol(sym, syms_anoms, asset_class=ac, cfg=cfg))

    healed = sum(1 for r in heal_results if r.action == "healed")
    quarantined = sum(1 for r in heal_results if r.action in {"quarantined", "failed"})
    summary = {
        "total": len(universe),
        "clean": len(universe) - len(flagged_syms),
        "flagged": len(flagged_syms),
        "healed": healed,
        "quarantined": quarantined,
    }
    review = {
        "run_at": run_at, "apply_mode": apply, "summary": summary,
        "anomalies": [asdict(a) for a in all_anoms],
        "heal_results": [{**asdict(r), "before": [asdict(a) for a in r.before], "after": [asdict(a) for a in r.after]} for r in heal_results],
    }
    _REVIEW_FILE.parent.mkdir(parents=True, exist_ok=True)
    _REVIEW_FILE.write_text(json.dumps(review, indent=2, ensure_ascii=False, default=str))
    logger.info("Integrity check: %s", summary)
    return review


def main() -> int:
    p = argparse.ArgumentParser(description="Stoxy data-integrity check + heal")
    p.add_argument("--apply", action="store_true", help="Heal confirmed issues (default: check only)")
    p.add_argument("--symbols", default=None, help="Comma-separated subset")
    args = p.parse_args()
    syms = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else None
    out = run_integrity_check(apply=args.apply, symbols=syms)
    s = out["summary"]
    unresolved = s["flagged"] - s["healed"]
    if unresolved > 0:
        logger.warning("%d symbol(s) need review — see %s", unresolved, _REVIEW_FILE)
        return 1
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
