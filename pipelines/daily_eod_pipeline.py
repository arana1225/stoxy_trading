#!/usr/bin/env python3

"""
Stoxy MVP Production Daily EOD Pipeline
---------------------------------------

Execution Order (STRICT):

1. Confirm trading day
2. Validate source readiness
3. Fetch latest EOD OHLCV
4. Build base stock features
5. Refresh daily enrichment layers
6. Merge enrichment layers into features
7. Run daily predictions (EOD mode)
8. Evaluate due predictions
9. Aggregate daily metrics
10. Run diagnosis
11. Refresh Top Picks cache

If any CRITICAL step fails → pipeline stops immediately.
"""
from stocks.data_ingestion.fetch_stocks_ohlcv_daily import is_trading_day
import argparse
import logging
import os
import subprocess
from dotenv import load_dotenv, find_dotenv
from pathlib import Path
import sys
import datetime

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# -----------------------------------------------------
# Load environment variables for Cron execution
# -----------------------------------------------------
dotenv_path = find_dotenv()
if dotenv_path:
    load_dotenv(dotenv_path)
else:
    print("[WARNING] .env file not found")


# ---------------------------------------------------------
# Logging Setup
# ---------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

logger = logging.getLogger("stoxy.daily_pipeline")
last_trading_day = datetime.datetime.now().date()
logger.info("===================================================")
logger.info(f"PIPELINE RUN STARTED: {datetime.datetime.now()}")
logger.info(f"Expected market date: {last_trading_day}")
logger.info("===================================================")

# ---------------------------------------------------------
# Safe Module Runner
# ---------------------------------------------------------


def run_module(module_name: str, critical: bool = True):
    """
    Executes a Python module using -m.
    If critical=True → pipeline stops on failure.
    """
    logger.info(f"\n===== RUNNING: {module_name} =====")

    result = subprocess.run(
        [sys.executable, "-m", module_name],

    )

    if result.returncode != 0:
        logger.error(f"[FAILED] {module_name}")
        if critical:
            logger.error("Critical failure. Stopping pipeline.")
            sys.exit(1)
    else:
        logger.info(f"[SUCCESS] {module_name}")


# ---------------------------------------------------------
# Main Execution
# ---------------------------------------------------------
def _run_fetch_phase(cfg):
    """Rate-limited external FETCH steps (OHLCV, fundamentals, news, macro, …).

    Chunk-aware: when STOXY_UNIVERSE_CHUNK is set, every module's get_universe()
    returns only that slice, so staggered cron runs cover NSE-500 over time
    without tripping yfinance/Screener/NSE rate limits.
    """
    from stocks.data_ingestion.refresh_policy import (
        build_weekly_readiness_report,
        should_refresh_domain,
    )
    from stocks.data_ingestion.source_readiness import ensure_source_readiness

    logger.info("[PIPELINE] FETCH phase starting.")

    # -------------------------------------
    # 0.5️⃣ Validate source readiness
    # -------------------------------------
    try:
        readiness_report = ensure_source_readiness(cfg, logger_override=logger)
        logger.info(
            "[PIPELINE] Source readiness sample tickers: %s",
            ", ".join(readiness_report.get("sample_tickers", [])),
        )
    except Exception as exc:
        logger.error("[PIPELINE] Source readiness failed: %s", exc)
        sys.exit(1)

    weekly_readiness = build_weekly_readiness_report(cfg)
    for domain, status in weekly_readiness.get("domains", {}).items():
        logger.info(
            "[PIPELINE] Weekly readiness | %s | cadence=%s | files=%s | latest_age_days=%s | ready=%s",
            domain,
            status.get("cadence"),
            status.get("file_count"),
            f"{status['latest_age_days']:.2f}" if status.get(
                "latest_age_days") is not None else "n/a",
            status.get("ready_for_weekend_training"),
        )

    # -------------------------------------
    # 1️⃣ Fetch latest EOD OHLCV (CRITICAL)
    # -------------------------------------
    run_module(
        "stocks.data_ingestion.fetch_stocks_ohlcv_daily",
        critical=True
    )

    # -------------------------------------
    # 3️⃣ Refresh daily enrichment layers
    # Slow-moving fundamentals / insider / corp actions are refreshed
    # offline and merged into features before prediction snapshots are built.
    # -------------------------------------
    refresh_plan = [
        ("fundamentals", "stocks.data_ingestion.fetch_fundamentals"),
        ("corporate_actions", "stocks.data_ingestion.fetch_corporate_actions"),
        ("insider_transactions", "stocks.data_ingestion.fetch_insider_transactions"),
        ("news_sentiment", "stocks.data_ingestion.fetch_news_sentiment"),
    ]
    for domain, module_name in refresh_plan:
        should_refresh, reason, status = should_refresh_domain(cfg, domain)
        if should_refresh:
            logger.info(
                "[PIPELINE] Refreshing %s via %s (%s)",
                domain,
                module_name,
                reason,
            )
            run_module(module_name, critical=False)
        else:
            logger.info(
                "[PIPELINE] Skipping %s refresh (%s, files=%s, latest_age_days=%.2f)",
                domain,
                reason,
                status.file_count,
                status.latest_age_days or 0.0,
            )

    # -------------------------------------
    # 3.5️⃣ FII/DII daily flow fetch (non-critical: NSE API occasionally down)
    # Screener.in scrn_* features are refreshed weekly on the training day.
    # -------------------------------------
    run_module(
        "stocks.data_ingestion.fetch_fii_dii",
        critical=False
    )
    # Global macro: USD/INR + NASDAQ (critical for IT sector signal)
    run_module(
        "stocks.data_ingestion.fetch_global_macro",
        critical=False
    )
    # M&A events: mergers, demergers, amalgamations — structural break flags.
    # Non-critical: manual_corporate_events.yaml is always present as fallback.
    # Re-runs are idempotent (deduplicates on ticker+date).
    run_module(
        "stocks.data_ingestion.fetch_ma_events",
        critical=False
    )
    # Sector index OHLCV: incremental daily refresh of 11 NIFTY sectoral indices.
    run_module(
        "stocks.data_ingestion.fetch_sector_indices",
        critical=False
    )

    weekly_training_day = (cfg.get("refresh_policy", {}) or {}).get("weekly_training_day", "FRI").upper()
    is_training_day = datetime.datetime.now().strftime("%a").upper().startswith(weekly_training_day[:3])
    if is_training_day:
        logger.info("[PIPELINE] Training day (%s) — refreshing Screener.in fundamentals", weekly_training_day)
        run_module(
            "stocks.data_ingestion.fetch_screener_fundamentals",
            critical=False
        )

    logger.info("[PIPELINE] FETCH phase complete.")


def _run_build_phase(cfg):
    """Local feature BUILD + predictions — ALWAYS the full universe.

    Builds compute cross-sectional features (sector ranks, breadth, dispersion,
    universe percentiles) that need every symbol, so this phase must never be
    chunked. It is local compute (reads parquets), so it is not rate-limited.
    """
    logger.info("[PIPELINE] BUILD phase starting (full universe).")

    # -------------------------------------
    # Base stock features (needs OHLCV fetched in the fetch phase)
    # -------------------------------------
    run_module(
        "stocks.features.build_stock_features",
        critical=True
    )

    # -------------------------------------
    # 4️⃣ Merge enrichment layers into features
    # Builders must run even when upstream data is sparse so the feature schema
    # remains stable for model inference.
    # -------------------------------------
    run_module(
        "stocks.features.build_fundamental_features",
        critical=True
    )
    # Per-symbol fundamentals freshness check (Z02): catches any single ticker
    # whose content silently went stale (upstream truncation) while peers stayed
    # current — proactively, before a user sees it in chat. Never breaks the run.
    try:
        from stocks.data_ingestion.fundamentals_freshness_monitor import (
            scan_fundamentals_freshness,
            log_freshness_report,
        )
        _fresh_report = scan_fundamentals_freshness(cfg=cfg)
        log_freshness_report(_fresh_report, logger_override=logger)
    except Exception as exc:
        logger.warning("[PIPELINE] fundamentals freshness monitor failed: %s", exc)
    run_module(
        "stocks.features.build_corp_actions_features",
        critical=True
    )
    run_module(
        "stocks.features.build_insider_features",
        critical=True
    )
    run_module(
        "stocks.features.build_news_sentiment_features",
        critical=True
    )
    # FII/DII macro features merged into every symbol feature parquet (non-critical)
    run_module(
        "stocks.features.build_macro_features",
        critical=False
    )
    # Sector-relative features: excess returns vs sector, breadth, dispersion, rank (non-critical)
    run_module(
        "stocks.features.build_sector_features",
        critical=False
    )

    # -------------------------------------
    # 5️⃣ Run Daily Predictions (CRITICAL)
    # Must use EOD price_mode inside daily_predict
    # -------------------------------------
    run_module(
        "storage.prediction.daily_predict",
        critical=True
    )

    # -------------------------------------
    # 6️⃣ Evaluate Due Predictions
    # (Non-critical — may have no predictions)
    # -------------------------------------
    run_module(
        "storage.evaluation.evaluate_predictions",
        critical=False
    )

    # -------------------------------------
    # 7️⃣ Aggregate Daily Metrics (CRITICAL)
    # -------------------------------------
    run_module(
        "storage.evaluation.aggregate_daily_metrics",
        critical=True
    )

    # -------------------------------------
    # 8️⃣ Run Diagnosis (Non-critical)
    # -------------------------------------
    run_module(
        "stocks.models.diagnosis.run_daily_diagnosis",
        critical=False
    )

    run_module(
        "stocks.learning.learning_engine",
        critical=False
    )

    # -------------------------------------
    # 9️⃣ Refresh Top Picks (Non-critical)
    # -------------------------------------
    run_module(
        "scripts.refresh_top_picks",
        critical=False
    )

    logger.info("[PIPELINE] BUILD phase complete.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Stoxy daily EOD pipeline (phased + chunkable for NSE-500).")
    parser.add_argument(
        "--phase", choices=["fetch", "build", "all"], default="all",
        help="fetch = rate-limited external pulls (chunkable); "
             "build = full-universe feature build + predictions; all = both (default).")
    parser.add_argument(
        "--chunk", default=None,
        help="K/M (e.g. 2/5) — batch the FETCH phase across staggered cron runs. "
             "Ignored by the build phase, which always uses the full universe.")
    args = parser.parse_args(argv)

    from core.config import load_stocks_config
    cfg = load_stocks_config()
    logger.info("[PIPELINE] phase=%s chunk=%s", args.phase, args.chunk or "full")

    if args.phase in ("fetch", "all"):
        if args.chunk:
            from core.config import _parse_chunk_spec
            _parse_chunk_spec(args.chunk)  # fail loud on a bad spec before any work
            os.environ["STOXY_UNIVERSE_CHUNK"] = args.chunk
        try:
            _run_fetch_phase(cfg)
        finally:
            os.environ.pop("STOXY_UNIVERSE_CHUNK", None)

    if args.phase in ("build", "all"):
        # Cross-sectional builds must see every symbol → never chunk the build.
        os.environ.pop("STOXY_UNIVERSE_CHUNK", None)
        if args.chunk and args.phase == "build":
            logger.warning(
                "[PIPELINE] --chunk ignored in build phase (builds need the full universe)")
        _run_build_phase(cfg)

    logger.info("\n===== DAILY PIPELINE COMPLETED SUCCESSFULLY =====\n")


if __name__ == "__main__":
    main()
