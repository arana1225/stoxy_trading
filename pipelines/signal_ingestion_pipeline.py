"""
Phase 1 — Signal ingestion pipeline.

Runs post-market (after EOD data is available) to populate signal_scores for all
symbols in the active universe.  Can be invoked directly or called from cron/scheduler.

Usage:
    python -m pipelines.signal_ingestion_pipeline              # all universe symbols
    python -m pipelines.signal_ingestion_pipeline --symbols RELIANCE TCS INFY

The pipeline:
  1. Loads the active universe from config (universe-as-data, never hardcoded — §3.11).
  2. For each symbol, runs:
       a. write_technical_scores() — 5 technical dims, horizon='21d'
       b. write_core_scores()      — 5 fundamental dims × 4 horizons
  3. Logs a run summary: symbols processed, rows written, errors.
  4. Is idempotent: safe to re-run for the same trading session.

§7.1 gates enforced by callers:
  - Provenance completeness: every row has source_feature + computed_at (enforced in writers).
  - Idempotency: callers upsert by PK; re-running produces the same result.
  - Volume anomaly alert: final log shows per-symbol row counts; op team monitors for drops.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from typing import Optional
import zoneinfo

logger = logging.getLogger("stoxy.pipelines.signal_ingestion")

# §7.1 SLA: post-market recompute must finish within this many minutes of market close
_IST = zoneinfo.ZoneInfo("Asia/Kolkata")
_MARKET_CLOSE_HOUR = 15
_MARKET_CLOSE_MINUTE = 30
_SLA_BUFFER_MINUTES = 30  # recompute must complete by 16:00 IST


def _check_sla(run_started_at: dt.datetime, duration_s: float) -> None:
    """Emit a CRITICAL log if the pipeline missed its post-market SLA.

    The SLA requires that a post-market run started after market close (15:30 IST)
    completes before 16:00 IST.  Runs triggered before market close (e.g. backfills)
    are exempt — the SLA only applies to post-market scheduled runs.
    """
    now_ist = dt.datetime.now(tz=_IST)
    started_ist = run_started_at.astimezone(_IST)

    market_close_today = started_ist.replace(
        hour=_MARKET_CLOSE_HOUR, minute=_MARKET_CLOSE_MINUTE, second=0, microsecond=0
    )
    sla_deadline = market_close_today + dt.timedelta(minutes=_SLA_BUFFER_MINUTES)

    # Only check SLA for runs that started after market close
    if started_ist < market_close_today:
        logger.debug(
            "signal_ingestion: SLA check skipped — run started before market close "
            "(pre-market/backfill run, not subject to post-market SLA)"
        )
        return

    completed_at = started_ist + dt.timedelta(seconds=duration_s)
    if completed_at > sla_deadline:
        overrun_min = (completed_at - sla_deadline).total_seconds() / 60
        logger.critical(
            "signal_ingestion SLA BREACH: post-market recompute completed at %s IST "
            "— %.1f min past SLA deadline of %s IST (market_close=%s + buffer=%dmin). "
            "duration=%.1fs  action=investigate signal freshness immediately",
            completed_at.strftime("%H:%M:%S"),
            overrun_min,
            sla_deadline.strftime("%H:%M:%S"),
            market_close_today.strftime("%H:%M"),
            _SLA_BUFFER_MINUTES,
            duration_s,
        )
    else:
        slack_min = (sla_deadline - completed_at).total_seconds() / 60
        logger.info(
            "signal_ingestion SLA OK: completed at %s IST — %.1f min before deadline of %s IST",
            completed_at.strftime("%H:%M:%S"),
            slack_min,
            sla_deadline.strftime("%H:%M:%S"),
        )


# ---------------------------------------------------------------------------
# Universe loader — config-driven, never hardcoded (§3.11 invariant)
# ---------------------------------------------------------------------------

def _load_universe() -> list[str]:
    """Return the canonical app universe (NSE 500), config-driven.

    Uses core.config.get_universe() — the same NSE-500 source every pre-training
    step reads — so the signal layer covers the whole universe and reports its own
    coverage gaps. Symbols without a feature parquet are skipped downstream by
    core_writer/signal_writer (graceful degradation). Universe-as-data (§3.11):
    adding a symbol means updating config/nse500_symbols.json, not code.
    """
    try:
        from core.config import get_universe
        symbols = get_universe()
        if symbols:
            return [s.upper() for s in symbols]
    except Exception as exc:
        logger.warning("_load_universe: get_universe failed: %s", exc)

    # Fallback: discover from feature parquet directory
    import os
    from core.config import load_stocks_config
    try:
        cfg = load_stocks_config()
        features_dir = os.path.join(cfg.get("output_dir", "stocks/outputs"), "features")
        symbols = [
            f.replace("_features.parquet", "").upper()
            for f in os.listdir(features_dir)
            if f.endswith("_features.parquet")
        ]
        logger.info("_load_universe: discovered %d symbols from feature dir", len(symbols))
        return sorted(symbols)
    except Exception as exc:
        logger.error("_load_universe: fallback discovery failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Per-symbol runner
# ---------------------------------------------------------------------------

def _run_symbol(symbol: str) -> dict:
    """Run both signal writers for one symbol.  Returns a result dict."""
    from services.signals.signal_writer import write_technical_scores
    from services.signals.core_writer import write_core_scores

    result = {"symbol": symbol, "technical": 0, "core": 0, "error": None}
    try:
        result["technical"] = write_technical_scores(symbol)
    except Exception as exc:
        logger.error("signal_ingestion: technical writer failed for %s: %s", symbol, exc)
        result["error"] = str(exc)

    try:
        result["core"] = write_core_scores(symbol)
    except Exception as exc:
        logger.error("signal_ingestion: core writer failed for %s: %s", symbol, exc)
        if result["error"] is None:
            result["error"] = str(exc)

    return result


# ---------------------------------------------------------------------------
# Pipeline entry point
# ---------------------------------------------------------------------------

def run(
    symbols: Optional[list[str]] = None,
    *,
    log_level: str = "INFO",
) -> dict:
    """Run the signal ingestion pipeline.

    Args:
        symbols: explicit list of symbols to process; None = full universe.
        log_level: logging level string.

    Returns:
        Summary dict: {total, success, skipped, errors, rows_written, duration_s}.
    """
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    start = dt.datetime.utcnow()

    universe = symbols if symbols else _load_universe()
    if not universe:
        logger.error("signal_ingestion: universe is empty — aborting")
        return {"total": 0, "success": 0, "skipped": 0, "errors": 0, "rows_written": 0, "duration_s": 0}

    logger.info("signal_ingestion: starting — %d symbols", len(universe))

    summary = {"total": len(universe), "success": 0, "skipped": 0, "errors": 0, "rows_written": 0}

    for symbol in universe:
        result = _run_symbol(symbol)
        rows = result["technical"] + result["core"]
        summary["rows_written"] += rows
        if result["error"]:
            summary["errors"] += 1
            logger.warning("signal_ingestion: %s — FAILED: %s", symbol, result["error"])
        elif rows == 0:
            summary["skipped"] += 1
            logger.debug("signal_ingestion: %s — SKIPPED (no feature data)", symbol)
        else:
            summary["success"] += 1
            logger.debug(
                "signal_ingestion: %s — OK (technical=%d core=%d)",
                symbol, result["technical"], result["core"],
            )

    # §7.1 coverage tier assignment — must run after signal writing so
    # compute_symbol_tier sees the freshly written signal_scores rows.
    logger.info("signal_ingestion: assigning coverage tiers — %d symbols", len(universe))
    try:
        from services.signals.coverage_tier import assign_coverage_tiers
        tier_summary = assign_coverage_tiers(universe)
        summary["tier_signal_grade"] = tier_summary["signal_grade"]
        summary["tier_doc_grade"] = tier_summary["doc_grade"]
        summary["tier_thin"] = tier_summary["thin"]
    except Exception as exc:
        logger.error("signal_ingestion: coverage tier assignment failed: %s", exc)
        summary["tier_signal_grade"] = 0
        summary["tier_doc_grade"] = 0
        summary["tier_thin"] = 0

    duration = (dt.datetime.utcnow() - start).total_seconds()
    summary["duration_s"] = round(duration, 1)

    # §7.1 volume anomaly log — op team monitors for unexpected drops
    logger.info(
        "signal_ingestion: DONE — total=%d success=%d skipped=%d errors=%d "
        "rows_written=%d tier[sg=%d dg=%d thin=%d] duration=%.1fs",
        summary["total"], summary["success"], summary["skipped"],
        summary["errors"], summary["rows_written"],
        summary.get("tier_signal_grade", 0),
        summary.get("tier_doc_grade", 0),
        summary.get("tier_thin", 0),
        summary["duration_s"],
    )

    # §7.1 SLA monitoring — alert if post-market recompute misses the 16:00 IST deadline
    _check_sla(run_started_at=start.replace(tzinfo=dt.timezone.utc), duration_s=duration)

    return summary


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 1 signal ingestion pipeline")
    parser.add_argument("--symbols", nargs="*", help="Symbols to process (default: full universe)")
    parser.add_argument("--log-level", default="INFO", help="Logging level")
    args = parser.parse_args()
    result = run(symbols=args.symbols or None, log_level=args.log_level)
    sys.exit(0 if result.get("errors", 0) == 0 else 1)
