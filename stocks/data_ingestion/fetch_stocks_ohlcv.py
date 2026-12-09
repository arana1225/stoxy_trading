#!/usr/bin/env python3
# File: stocks/data_ingestion/fetch_stocks_ohlcv.py

import os
import time
import random
import logging
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
from dotenv import load_dotenv, find_dotenv
from core.config import load_stocks_config, get_universe
from core.zerodha_client import get_kite_client

logger = logging.getLogger("stocks.fetch_ohlcv")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)


# ---------------------------------------------------------
# Split / adjustment-seam detection
# ---------------------------------------------------------

def _overlap_divergence(df_existing, df_new) -> float:
    """Median ratio existing/new over dates present in BOTH frames. ~1.0 means
    consistent basis; far from 1.0 means an upstream split/adjustment seam."""
    import pandas as pd
    if df_existing is None or df_new is None or df_existing.empty or df_new.empty:
        return 1.0
    a = df_existing[["Date", "close"]].copy(); a["Date"] = pd.to_datetime(a["Date"])
    b = df_new[["Date", "close"]].copy(); b["Date"] = pd.to_datetime(b["Date"])
    merged = a.merge(b, on="Date", suffixes=("_old", "_new"))
    merged = merged[(merged["close_new"] != 0)]
    if merged.empty:
        return 1.0
    return float((merged["close_old"] / merged["close_new"]).median())


# ---------------------------------------------------------
# Rate-limited Zerodha call
# ---------------------------------------------------------

def fetch_historical_with_retry(client, token, start, end, interval):

    retries = 5

    for attempt in range(retries):
        try:

            return client.historical_data(
                instrument_token=token,
                from_date=start,
                to_date=end,
                interval=interval,
                continuous=False
            )

        except Exception as e:

            if "Too many requests" in str(e):

                wait = 2 + random.random()

                logger.warning(
                    f"Rate limit hit. Sleeping {wait:.2f}s before retry")

                time.sleep(wait)

            else:
                raise

    raise RuntimeError("Failed after retries")


# ---------------------------------------------------------
# Incremental fetch for one symbol
# ---------------------------------------------------------

def fetch_and_append(
    client,
    symbol,
    token,
    start_date,
    end_date,
    output_dir,
    interval
):

    result = {
        "symbol": symbol,
        "status": "unknown",
        "rows_added": 0,
        "total_rows": None,
        "last_date": None,
        "error": None,
    }

    try:

        filepath = os.path.join(output_dir, f"{symbol}_ohlcv.parquet")

        # ---------------------------------------
        # Determine fetch start date
        # ---------------------------------------

        if os.path.exists(filepath):

            df_existing = pd.read_parquet(filepath)

            df_existing["Date"] = pd.to_datetime(df_existing["Date"])

            last_date = df_existing["Date"].max().date()

            OVERLAP_DAYS = 7
            start_fetch = last_date - timedelta(days=OVERLAP_DAYS)  # re-fetch a small overlap to detect splits

        else:

            df_existing = None
            start_fetch = datetime.strptime(start_date, "%Y-%m-%d").date()

        end_fetch = datetime.strptime(end_date, "%Y-%m-%d").date()

        if start_fetch > end_fetch:

            logger.info(f"{symbol}: already up-to-date")
            result["status"] = "up_to_date"
            result["last_date"] = str(last_date)
            result["total_rows"] = len(
                df_existing) if df_existing is not None else 0
            return result

        logger.info(f"{symbol}: fetching {start_fetch} → {end_fetch}")

        # ---------------------------------------
        # Fetch Zerodha data (chunked — Kite limit is 2000 days per request)
        # ---------------------------------------

        KITE_MAX_DAYS = 1800  # keep under the 2000-day hard limit with headroom
        data = []
        chunk_start = start_fetch
        while chunk_start <= end_fetch:
            chunk_end = min(chunk_start + timedelta(days=KITE_MAX_DAYS), end_fetch)
            chunk_data = fetch_historical_with_retry(
                client,
                token,
                chunk_start.strftime("%Y-%m-%d"),
                chunk_end.strftime("%Y-%m-%d"),
                interval
            )
            if chunk_data:
                data.extend(chunk_data)
            chunk_start = chunk_end + timedelta(days=1)

        if not data:

            logger.warning(f"{symbol}: no new candles")
            result["status"] = "no_new_candles"
            result["last_date"] = str(start_fetch - timedelta(days=1))
            result["total_rows"] = len(
                df_existing) if df_existing is not None else 0
            return result

        df_new = pd.DataFrame(data)

        if "date" in df_new.columns:
            df_new.rename(columns={"date": "Date"}, inplace=True)

        df_new["Date"] = pd.to_datetime(df_new["Date"])

        df_new["Ticker"] = symbol

        # ---------------------------------------
        # Merge with existing dataset
        # ---------------------------------------

        if df_existing is not None:

            div = _overlap_divergence(df_existing, df_new)
            if div < 0.95 or div > 1.05:
                logger.warning(
                    "%s: overlap divergence %.3f — split/adjustment seam detected; "
                    "removing stored file to force full re-adjust on next fetch", symbol, div)
                if os.path.exists(filepath):
                    os.remove(filepath)
                result["status"] = "split_detected_full_refetch_needed"
                result["last_date"] = str(last_date)
                return result

            before = len(df_existing)

            df_all = pd.concat([df_existing, df_new])

            df_all = df_all.drop_duplicates(subset=["Date"])

            df_all = df_all.sort_values("Date")

            after = len(df_all)

            df_all.to_parquet(filepath, index=False)

            logger.info(
                f"{symbol}: appended {after-before} rows | total={after}"
            )
            result["status"] = "appended"
            result["rows_added"] = max(after - before, 0)
            result["total_rows"] = after
            result["last_date"] = str(df_all["Date"].max().date())

        else:

            df_new = df_new.sort_values("Date")

            df_new.to_parquet(filepath, index=False)

            logger.info(
                f"{symbol}: created dataset | rows={len(df_new)}"
            )
            result["status"] = "created"
            result["rows_added"] = len(df_new)
            result["total_rows"] = len(df_new)
            result["last_date"] = str(df_new["Date"].max().date())

        return result

    except Exception as e:

        logger.error(f"{symbol}: ingestion failed → {e}", exc_info=True)
        result["status"] = "failed"
        result["error"] = str(e)
        return result


# ---------------------------------------------------------
# Batch fetch
# ---------------------------------------------------------

def batch_fetch_ohlcv(cfg: dict | None = None):

    load_dotenv(find_dotenv())

    cfg = cfg or load_stocks_config()

    tickers = get_universe(cfg)

    from core.zerodha_utils import get_instrument_tokens_map

    tokens = get_instrument_tokens_map(tickers)

    if not tickers:
        logger.error("No tickers configured")
        raise RuntimeError("No tickers configured")

    missing_tokens = [symbol for symbol in tickers if symbol not in tokens]
    if missing_tokens:
        raise RuntimeError(
            "Missing instrument tokens for symbols: " +
            ", ".join(missing_tokens)
        )

    client = get_kite_client()

    # ---------------------------------------
    # Date config
    # ---------------------------------------

    date_cfg = cfg.get("date_range", {})

    start_date = date_cfg.get("from", "2026-03-07")

    end_date = date_cfg.get("to")

    if end_date is None:
        end_date = datetime.now().strftime("%Y-%m-%d")

    logger.info(f"OHLCV ingestion window: {start_date} → {end_date}")

    base_dir = cfg["output_dir"]

    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")

    os.makedirs(ohlcv_dir, exist_ok=True)

    # ---------------------------------------
    # Controlled parallelism
    # ---------------------------------------

    workers = cfg.get("fetch_max_workers", 2)
    results = []

    with ThreadPoolExecutor(max_workers=workers) as executor:

        futures = {

            executor.submit(
                fetch_and_append,
                client,
                symbol,
                tokens[symbol],
                start_date,
                end_date,
                ohlcv_dir,
                cfg.get("interval", "day")
            ): symbol

            for symbol in tickers
        }

        for future in as_completed(futures):

            symbol = futures[future]

            try:
                result = future.result()
                if result is None:
                    result = {
                        "symbol": symbol,
                        "status": "failed",
                        "rows_added": 0,
                        "total_rows": None,
                        "last_date": None,
                        "error": "No result returned by worker",
                    }
                results.append(result)

            except Exception as e:

                logger.error(f"{symbol}: unhandled error → {e}", exc_info=True)
                results.append({
                    "symbol": symbol,
                    "status": "failed",
                    "rows_added": 0,
                    "total_rows": None,
                    "last_date": None,
                    "error": str(e),
                })

# ---------------------------------------
    # DATA QUALITY VALIDATION (ADD HERE)
    # ---------------------------------------

    logger.info("Running Stoxy Data Quality Engine")

    from stocks.data_validation.stoxy_data_quality import validate_all_ohlcv

    scores = validate_all_ohlcv(ohlcv_dir, symbols=set(tickers))

    logger.info(f"Dataset quality scores: {scores}")

    quality_cfg = cfg.get("data_quality", {}) or {}
    min_quality_score = float(quality_cfg.get("min_ohlcv_quality_score", 70.0))
    low_quality = {
        symbol: score for symbol, score in scores.items()
        if float(score) < min_quality_score
    }
    failures = [result for result in results if result.get(
        "status") == "failed"]
    summary = {
        "total": len(results),
        "created": sum(result.get("status") == "created" for result in results),
        "appended": sum(result.get("status") == "appended" for result in results),
        "up_to_date": sum(result.get("status") == "up_to_date" for result in results),
        "no_new_candles": sum(result.get("status") == "no_new_candles" for result in results),
        "failed": len(failures),
        "min_quality_score": min_quality_score,
        "low_quality_symbols": sorted(low_quality.keys()),
    }
    logger.info("OHLCV refresh summary: %s", summary)

    if failures:
        failure_text = "; ".join(
            f"{result['symbol']}: {result.get('error', 'unknown error')}"
            for result in failures
        )
        raise RuntimeError(
            f"OHLCV refresh had symbol failures: {failure_text}")

    if low_quality:
        raise RuntimeError(
            "OHLCV quality below threshold "
            f"{min_quality_score}: "
            + ", ".join(f"{symbol}={score}" for symbol,
                        score in low_quality.items())
        )

    return {
        "results": results,
        "scores": scores,
        "summary": summary,
    }

# ---------------------------------------------------------


if __name__ == "__main__":

    batch_fetch_ohlcv()
