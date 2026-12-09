"""
Daily Data Ingestion Pipeline
---------------------------------
Runs all four citation-store pipelines:
  1. NSE 500 universe refresh (Mondays, skips other days if file exists)
  2. News + filings poll (yfinance + Finnhub + LiveMint RSS)
  3. Fundamentals ingestion (yfinance info for full NSE 500)

Schedule (cron, 17:00 IST weekdays):
  30 11 * * 1-5  cd /path/to/repo && venv311/bin/python -m pipelines.daily_ingestion_pipeline

Run manually: python -m pipelines.daily_ingestion_pipeline
"""
from __future__ import annotations
import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from core.config import get_universe

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("stoxy.daily_ingestion")

_NSE500_PATH = Path("config/nse500_symbols.json")
_LOG_DIR = Path("stocks/outputs/logs")


def _should_refresh_universe() -> bool:
    return datetime.now(timezone.utc).weekday() == 0  # Monday


def step_universe_refresh() -> dict:
    if not _should_refresh_universe() and _NSE500_PATH.exists():
        logger.info("Universe: skipping (not Monday and file exists)")
        return {"status": "skipped"}
    try:
        from scripts.update_nse500_universe import fetch_nse500_symbols
        symbols = fetch_nse500_symbols()
        _NSE500_PATH.parent.mkdir(parents=True, exist_ok=True)
        _NSE500_PATH.write_text(json.dumps(symbols, indent=2))
        logger.info("Universe: refreshed %d symbols", len(symbols))
        return {"status": "ok", "count": len(symbols)}
    except Exception as exc:
        logger.error("Universe refresh failed: %s", exc)
        return {"status": "error", "error": str(exc)}


def step_news_and_filings() -> dict:
    try:
        from services.news_pipeline.daily_poller import run_daily_poll
        summary = run_daily_poll()
        logger.info("News+filings: %s", summary)
        return {"status": "ok", **summary}
    except Exception as exc:
        logger.error("News+filings poll failed: %s", exc)
        return {"status": "error", "error": str(exc)}


def step_fundamentals() -> dict:
    try:
        # Chunk-aware (via STOXY_UNIVERSE_CHUNK) so staggered cron runs batch the
        # per-symbol yfinance pulls instead of hitting all 504 at once.
        symbols: list[str] = get_universe()
        if not symbols:
            return {"status": "skipped", "reason": "no symbols"}
        from scripts.ingest_fundamentals import ingest_symbol_fundamentals
        written = 0
        errors = 0
        for sym in symbols:
            r = ingest_symbol_fundamentals(sym)
            written += r
            errors += 1 - r
        logger.info("Fundamentals: written=%d errors=%d / %d", written, errors, len(symbols))
        return {"status": "ok", "written": written, "errors": errors, "total": len(symbols)}
    except Exception as exc:
        logger.error("Fundamentals ingestion failed: %s", exc)
        return {"status": "error", "error": str(exc)}


def step_definitions_check() -> dict:
    """
    Weekly check of volatile regulatory definitions (tax rates, SEBI rules).
    Runs on Mondays. Check-only — does not auto-apply to DB.
    Writes config/definitions_review.json with findings.
    Run 'python -m scripts.refresh_definitions --apply' after human review.
    """
    if datetime.now(timezone.utc).weekday() != 0:  # 0 = Monday
        logger.info("Definitions check: skipping (not Monday)")
        return {"status": "skipped"}
    try:
        from scripts.refresh_definitions import refresh_definitions
        summary = refresh_definitions(apply=False)["summary"]
        if summary["needs_review"] > 0:
            logger.warning(
                "Definitions check: %d entries could not be confirmed — "
                "see config/definitions_review.json and run "
                "'python -m scripts.refresh_definitions --apply' after review",
                summary["needs_review"],
            )
        else:
            logger.info("Definitions check: all %d volatile entries confirmed", summary["confirmed"])
        return {"status": "ok", **summary}
    except Exception as exc:
        logger.error("Definitions check failed: %s", exc)
        return {"status": "error", "error": str(exc)}


def _integrity_auto_heal() -> bool:
    from core.config import load_stocks_config
    return bool(load_stocks_config().get("data_quality", {}).get("integrity_auto_heal", True))


def _integrity_run(apply: bool, **kwargs) -> dict:
    from pipelines.data_integrity import run_integrity_check
    return run_integrity_check(apply=apply)


def step_data_integrity_check() -> dict:
    """
    Daily scan for corrupt/stale market data. Heals with safety rails when
    data_quality.integrity_auto_heal is true; otherwise check-only and points
    at config/data_integrity_review.json. Never raises out of the pipeline.
    """
    try:
        apply = _integrity_auto_heal()
        summary = _integrity_run(apply=apply)["summary"]
        unresolved = summary["flagged"] - summary["healed"]
        if unresolved > 0:
            logger.warning(
                "Data integrity: %d symbol(s) need review — see config/data_integrity_review.json "
                "(run 'python -m pipelines.data_integrity --apply')", unresolved,
            )
        else:
            logger.info("Data integrity: all clean or healed (%s)", summary)
        return {"status": "ok", **summary}
    except Exception as exc:
        logger.error("Data integrity check failed: %s", exc)
        return {"status": "error", "error": str(exc)}


def run_daily_ingestion() -> dict:
    """Run all ingestion steps. Returns summary dict."""
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    logger.info("=== Daily ingestion pipeline starting: %s ===", date_str)

    results = {
        "date": date_str,
        "universe": step_universe_refresh(),
        "news_filings": step_news_and_filings(),
        "fundamentals": step_fundamentals(),
        "definitions_check": step_definitions_check(),
        "data_integrity": step_data_integrity_check(),
    }

    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = _LOG_DIR / f"ingestion_{date_str}.json"
    log_file.write_text(json.dumps(results, indent=2))
    logger.info("=== Ingestion complete. Log: %s ===", log_file)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Stoxy daily citation-store ingestion (chunkable fundamentals).")
    parser.add_argument(
        "--chunk", default=None,
        help="K/M (e.g. 2/5) — batch the per-symbol fundamentals ingestion across "
             "staggered cron runs. The news poller already self-batches by rotation.")
    args = parser.parse_args(argv)

    if args.chunk:
        from core.config import _parse_chunk_spec
        _parse_chunk_spec(args.chunk)  # fail loud on a bad spec
        os.environ["STOXY_UNIVERSE_CHUNK"] = args.chunk
    try:
        results = run_daily_ingestion()
    finally:
        os.environ.pop("STOXY_UNIVERSE_CHUNK", None)

    errors = [k for k, v in results.items() if isinstance(v, dict) and v.get("status") == "error"]
    if errors:
        logger.error("Steps failed: %s", errors)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
