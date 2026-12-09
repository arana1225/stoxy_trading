"""
Per-symbol fundamentals freshness monitor — Z02 permanent fix (keystone).

The weekly readiness report (refresh_policy.py) tracks freshness per DOMAIN by
file mtime. It cannot see a single ticker whose CONTENT silently goes stale while
its peers stay current — which is exactly how HDFCBANK sat ~350 days behind (its
quarterly statements truncated upstream) without anything firing until a user saw
the staleness note in chat.

This monitor scans EVERY symbol's content age — preferring the user-facing
`fundamentals_age_days` (from the features parquet, what the digest surfaces) and
falling back to the latest statement-row date in the fundamentals parquet — and
flags any symbol exceeding a threshold. Run it in the daily pipeline so the next
silent gap is caught by ops, proactively, not by a user.

Public API:
    scan_fundamentals_freshness(output_dir=None, symbols=None, *, now=None,
                                max_age_days=120, cfg=None) -> dict
    log_freshness_report(report, logger=None) -> None
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd

logger = logging.getLogger("stoxy.fundamentals_freshness_monitor")

# A symbol whose fundamentals content is older than this (days) is flagged. 120d
# tolerates normal quarterly filing lag (a healthy post-results symbol is ~0–90d
# behind) while catching a symbol that has silently missed a full quarter+.
DEFAULT_MAX_AGE_DAYS = 120.0


def _latest_age_from_features(path: str, now: pd.Timestamp) -> Optional[float]:
    """Latest `fundamentals_age_days` from a features parquet (user-facing age).

    Reads only the matching column — features parquets are very wide (180+ cols),
    so a full read per symbol would make a universe scan needlessly slow.
    """
    try:
        import pyarrow.parquet as pq
        names = pq.ParquetFile(path).schema.names
    except Exception:
        return None
    age_col = next((c for c in names if "fundamentals_age" in c.lower()), None)
    if age_col is None:
        return None
    try:
        df = pd.read_parquet(path, columns=[age_col])
    except Exception:
        return None
    val = pd.to_numeric(df[age_col], errors="coerce").dropna()
    return float(val.iloc[-1]) if not val.empty else None


def _latest_date_from_fundamentals(path: str):
    """Latest statement-row date in a fundamentals parquet, or None."""
    try:
        df = pd.read_parquet(path, columns=["date"])
    except Exception:
        return None
    dates = pd.to_datetime(df["date"], errors="coerce").dropna()
    return dates.max() if not dates.empty else None


def scan_fundamentals_freshness(
    output_dir: Optional[str] = None,
    symbols: Optional[List[str]] = None,
    *,
    now: Optional[datetime] = None,
    max_age_days: float = DEFAULT_MAX_AGE_DAYS,
    cfg: Optional[dict] = None,
) -> Dict[str, Any]:
    """Scan each symbol's fundamentals content age and flag stale / missing ones.

    Returns:
      {
        generated_at, max_age_days, total,
        fresh_count,
        stale:   [{symbol, age_days, latest_date, source, path}],  # age > threshold
        missing: [symbol, ...],                                     # no usable data
        status: "ok" | "degraded",   # degraded if any stale or missing
      }
    """
    if output_dir is None or symbols is None:
        from core.config import load_stocks_config, get_universe
        cfg = cfg or load_stocks_config()
        output_dir = output_dir or cfg["output_dir"]
        # Scan the full NSE-500 universe so coverage gaps (universe members with
        # no data yet) surface as `missing`, not silently ignored.
        symbols = symbols or get_universe(cfg)

    now_ts = pd.to_datetime(now or datetime.now(timezone.utc)).tz_localize(None)
    fund_dir = os.path.join(output_dir, "fundamentals")
    feat_dir = os.path.join(output_dir, "features")

    stale: List[Dict[str, Any]] = []
    missing: List[str] = []
    fresh_count = 0

    for sym in symbols:
        feat_path = os.path.join(feat_dir, f"{sym}_features.parquet")
        fund_path = os.path.join(fund_dir, f"{sym}_fundamentals.parquet")

        age_days: Optional[float] = None
        latest_date: Optional[str] = None
        source: Optional[str] = None
        used_path: Optional[str] = None

        # Prefer the user-facing age (features parquet) — that's what chat shows.
        if os.path.exists(feat_path):
            fa = _latest_age_from_features(feat_path, now_ts)
            if fa is not None:
                age_days, source, used_path = fa, "features", feat_path

        # Fall back to the raw statement date in the fundamentals parquet.
        if age_days is None and os.path.exists(fund_path):
            ld = _latest_date_from_fundamentals(fund_path)
            if ld is not None:
                age_days = float((now_ts - ld).days)
                latest_date = ld.date().isoformat()
                source, used_path = "fundamentals", fund_path

        if age_days is None:
            missing.append(sym)
            continue

        if latest_date is None and used_path == feat_path:
            # Derive an as_of for context when using the features age.
            ld = _latest_date_from_fundamentals(fund_path) if os.path.exists(fund_path) else None
            latest_date = ld.date().isoformat() if ld is not None else None

        if age_days > max_age_days:
            stale.append({
                "symbol": sym,
                "age_days": round(age_days, 1),
                "latest_date": latest_date,
                "source": source,
                "path": used_path,
            })
        else:
            fresh_count += 1

    stale.sort(key=lambda x: x["age_days"], reverse=True)
    return {
        "generated_at": now_ts.isoformat(),
        "max_age_days": max_age_days,
        "total": len(symbols),
        "fresh_count": fresh_count,
        "stale": stale,
        "missing": missing,
        "status": "degraded" if (stale or missing) else "ok",
    }


def log_freshness_report(report: Dict[str, Any], logger_override: Optional[logging.Logger] = None) -> None:
    """Emit the report as log lines.

    Severity is deliberately split for an NSE-500-scale universe:
      * STALE (data existed and rotted) → WARNING — the real alarm.
      * MISSING (universe member with no data yet) → INFO — a coverage-rollout
        stat during scale-up, not a per-run alarm; logged as count + sample so a
        few hundred uncovered tail symbols don't flood the log.
    """
    lg = logger_override or logger
    total = report["total"] or 1
    covered = report["fresh_count"] + len(report["stale"])
    lg.info(
        "[FUND-FRESHNESS] %d symbols | covered=%d (%.0f%%) fresh=%d stale=%d missing=%d | threshold=%.0fd",
        report["total"], covered, 100.0 * covered / total, report["fresh_count"],
        len(report["stale"]), len(report["missing"]), report["max_age_days"],
    )
    for s in report["stale"]:
        lg.warning(
            "[FUND-FRESHNESS] STALE %s — %.0fd behind (latest %s, source=%s); "
            "upstream source likely truncated — backfill needed",
            s["symbol"], s["age_days"], s["latest_date"], s["source"],
        )
    if report["missing"]:
        sample = ", ".join(report["missing"][:15])
        more = f" (+{len(report['missing']) - 15} more)" if len(report["missing"]) > 15 else ""
        lg.info("[FUND-FRESHNESS] %d universe members not yet covered: %s%s",
                len(report["missing"]), sample, more)


if __name__ == "__main__":  # manual run: python -m stocks.data_ingestion.fundamentals_freshness_monitor
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rep = scan_fundamentals_freshness()
    log_freshness_report(rep)
