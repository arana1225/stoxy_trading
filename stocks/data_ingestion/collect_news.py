# stoxy/stocks/data_ingestion/collect_news.py

import os
import requests
import pandas as pd
from datetime import datetime, timedelta
from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.collect_news")

def fetch_finnhub_news(ticker, from_date, to_date, finnhub_api_key):
    """
    Fetch news headlines from Finnhub for a given ticker and date range.
    Returns a list of dicts (news articles).
    """
    url = (
        f"https://finnhub.io/api/v1/company-news?"
        f"symbol={ticker}&from={from_date}&to={to_date}&token={finnhub_api_key}"
    )
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        news = resp.json()
        return news[:10]  # Return latest 10 articles
    except Exception as e:
        logger.error(f"{ticker}: Finnhub news error: {e}")
        return []

def is_cache_valid(path, cache_minutes):
    """
    Returns True if file exists and is fresh within `cache_minutes`.
    """
    if not os.path.exists(path):
        return False
    mtime = datetime.fromtimestamp(os.path.getmtime(path))
    if datetime.now() - mtime < timedelta(minutes=cache_minutes):
        return True
    return False

def batch_collect_news(from_date, to_date):
    """
    Batch-fetches news for all tickers from from_date to to_date.
    Uses cache if news file is recent.
    """
    cfg = load_stocks_config()
    # Load API key from config or environment
    finnhub_api_key = cfg.get("finnhub_api_key", os.getenv("FINNHUB_API_KEY"))
    if not finnhub_api_key:
        raise RuntimeError("Finnhub API key not found in config or environment.")

    # Tickers to process
    tickers = cfg.get("underlyings", [])
    if not tickers:
        logger.error("No tickers specified in config.")
        return

    # Output/caching settings
    out_dir = os.path.join(cfg["output_dir"], "news")
    os.makedirs(out_dir, exist_ok=True)
    news_cfg = cfg.get("news", {})
    save_csv = news_cfg.get("save_csv", True)
    cache_minutes = news_cfg.get("cache_minutes", 60)

    logger.info(f"Collecting news for {len(tickers)} tickers from {from_date} to {to_date}")
    for ticker in tickers:
        path = os.path.join(out_dir, f"{ticker}_news.csv")
        # Use cache if file is fresh
        if is_cache_valid(path, cache_minutes):
            logger.info(f"{ticker}: using cached news file {path}")
            continue

        news = fetch_finnhub_news(ticker, from_date, to_date, finnhub_api_key)
        if not news:
            logger.warning(f"{ticker}: no news found for date range {from_date} to {to_date}")
            continue

        # Save as CSV if enabled
        if save_csv:
            pd.DataFrame(news).to_csv(path, index=False)
            logger.info(f"{ticker}: news saved → {path}")

if __name__ == "__main__":
    # CLI entry: use date_range from config if present, else default
    cfg = load_stocks_config()
    date_cfg = cfg.get("date_range", {})
    from_date = date_cfg.get("from", "2024-01-01")
    to_date = date_cfg.get("to", datetime.now().strftime('%Y-%m-%d'))
    batch_collect_news(from_date, to_date)
