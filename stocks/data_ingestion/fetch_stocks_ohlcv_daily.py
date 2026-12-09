#!/usr/bin/env python3

import os
import logging
from datetime import datetime, timedelta

import pandas as pd
from dotenv import load_dotenv, find_dotenv
from kiteconnect.exceptions import TokenException
from core.config import load_stocks_config, get_universe
from core.zerodha_client import get_kite_client
from core.zerodha_utils import get_instrument_tokens_map


# -----------------------------------------------------
# Logging Setup
# -----------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

logger = logging.getLogger("stocks.fetch_ohlcv_daily")


# -----------------------------------------------------
# Core Function (per symbol)
# -----------------------------------------------------


def is_trading_day(symbol="RELIANCE") -> bool:
    """
    Checks if today has a daily candle on Zerodha.
    Uses one liquid stock as reference.
    """

    today = datetime.now().date()

    try:
        client = get_kite_client()
        token = get_instrument_tokens_map([symbol])[symbol]

        data = client.historical_data(
            instrument_token=token,
            from_date=today.strftime("%Y-%m-%d"),
            to_date=today.strftime("%Y-%m-%d"),
            interval="day",
            continuous=False,
        )

        if not data:
            return False

        df = pd.DataFrame(data)
        return not df.empty

    except Exception:
        return False


def fetch_latest_ohlcv(symbol: str, cfg, client):
    try:
        logger.info(f"[START] Processing {symbol}")

        base_dir = cfg["output_dir"]
        ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
        os.makedirs(ohlcv_dir, exist_ok=True)

        filepath = os.path.join(ohlcv_dir, f"{symbol}_ohlcv.parquet")

        # -------------------------------------------------
        # Determine start date incrementally
        # -------------------------------------------------
        existing = None
        last_date = None

        if os.path.exists(filepath):
            existing = pd.read_parquet(filepath)
            if not existing.empty:
                last_date = pd.to_datetime(existing["Date"]).max().date()

        today = datetime.now().date()

        if last_date:
            start_date = last_date + timedelta(days=1)
            if start_date > today:
                logger.info(
                    f"[SKIP] {symbol} already up to date (last: {last_date})")
                return
        else:
            start_date = today - timedelta(days=30)
            logger.info(
                f"[BOOTSTRAP] {symbol} no file found, fetching 30 days history")

        logger.info(f"[FETCH] {symbol} from {start_date} to {today}")

        # -------------------------------------------------
        # Resolve instrument token
        # -------------------------------------------------
        try:
            tokens_map = get_instrument_tokens_map([symbol])
            token = tokens_map[symbol]
            logger.info(f"[TOKEN] {symbol} token resolved: {token}")
        except Exception as e:
            logger.error(f"[TOKEN_ERROR] {symbol}: {e}", exc_info=True)
            return

        # -------------------------------------------------
        # Fetch OHLCV
        # -------------------------------------------------
        try:
            data = client.historical_data(
                instrument_token=token,
                from_date=start_date.strftime("%Y-%m-%d"),
                to_date=today.strftime("%Y-%m-%d"),
                interval=cfg.get("interval", "day"),
                continuous=False,
            )
        except Exception as e:
            logger.error(f"[ZERODHA_FETCH_ERROR] {symbol}: {e}", exc_info=True)
            return

        if not data:
            logger.info(f"[NO_DATA] {symbol}: No new OHLCV rows returned")
            return

        logger.info(f"[DATA] {symbol}: {len(data)} rows fetched")

        # -------------------------------------------------
        # Append safely
        # -------------------------------------------------
        df_new = pd.DataFrame(data)

        if "date" in df_new.columns:
            df_new = df_new.rename(columns={"date": "Date"})

        df_new["Ticker"] = symbol

        if existing is not None:
            df_all = pd.concat([existing, df_new], ignore_index=True)
            df_all = df_all.drop_duplicates(subset=["Date"], keep="last")
            df_all = df_all.sort_values("Date")
        else:
            df_all = df_new

        df_all.to_parquet(filepath, index=False)

        logger.info(
            f"[SUCCESS] {symbol}: appended {len(df_new)} rows (latest: {df_all['Date'].max()})"
        )

    except Exception as e:
        logger.error(f"[UNEXPECTED_ERROR] {symbol}: {e}", exc_info=True)


# -----------------------------------------------------
# Batch Wrapper (Daily Runner)
# -----------------------------------------------------
def run_daily_fetch():
    logger.info("[DAILY_FETCH] Starting daily EOD OHLCV update")

    load_dotenv(find_dotenv())

    try:
        cfg = load_stocks_config()
    except Exception as e:
        logger.error(
            f"[CONFIG_ERROR] Failed loading config: {e}", exc_info=True)
        return

    symbols = get_universe(cfg)

    if not symbols:
        logger.error("[CONFIG_ERROR] No underlyings found in config")
        return

    logger.info(f"[DAILY_FETCH] Running for {len(symbols)} symbols")

    # -------------------------------------------------
    # Zerodha AUTH CHECK (CRITICAL GUARD)
    # -------------------------------------------------
    try:
        client = get_kite_client()

        # 🔎 Lightweight auth validation
        client.profile()

        logger.info("[ZERODHA] Authentication validated successfully")

    except TokenException as e:
        logger.critical(
            f"[ZERODHA_AUTH_FAILED] Invalid API credentials: {e}",
            exc_info=True
        )
        logger.critical("[DAILY_FETCH_ABORTED] Stopping entire pipeline.")
        return

    except Exception as e:
        logger.critical(
            f"[ZERODHA_CONNECTION_ERROR] Unexpected error during auth: {e}",
            exc_info=True
        )
        logger.critical("[DAILY_FETCH_ABORTED] Stopping entire pipeline.")
        return

    # -------------------------------------------------
    # Proceed only if auth succeeded
    # -------------------------------------------------
    for symbol in symbols:
        fetch_latest_ohlcv(symbol, cfg, client)

    logger.info("[DAILY_FETCH] Completed")


# -----------------------------------------------------
# Entry Point
# -----------------------------------------------------
if __name__ == "__main__":
    run_daily_fetch()
