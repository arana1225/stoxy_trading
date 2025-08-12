import os
import requests
import pandas as pd
from core.config import load_stocks_config
from dotenv import load_dotenv
from core.logging_utils import setup_logging

load_dotenv()
logger = setup_logging("stocks.fetch_corporate_actions")

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY")

def fetch_dividends(ticker, start, end):
    url = f"https://finnhub.io/api/v1/stock/dividend?symbol={ticker}&from={start}&to={end}&token={FINNHUB_API_KEY}"
    resp = requests.get(url)
    if resp.status_code == 200:
        try:
            data = resp.json()
            if isinstance(data, list):
                return data
            else:
                logger.warning(f"{ticker}: Finnhub dividend API returned non-list JSON: {data}")
                return []
        except Exception as e:
            logger.error(f"{ticker}: Could not decode JSON for dividends: {e}")
            return []
    else:
        logger.warning(f"{ticker}: Finnhub dividend API returned status {resp.status_code}")
        return []

def fetch_splits(ticker, start, end):
    url = f"https://finnhub.io/api/v1/stock/split?symbol={ticker}&from={start}&to={end}&token={FINNHUB_API_KEY}"
    resp = requests.get(url)
    if resp.status_code == 200:
        try:
            data = resp.json()
            if isinstance(data, list):
                return data
            else:
                logger.warning(f"{ticker}: Finnhub split API returned non-list JSON: {data}")
                return []
        except Exception as e:
            logger.error(f"{ticker}: Could not decode JSON for splits: {e}")
            return []
    else:
        logger.warning(f"{ticker}: Finnhub split API returned status {resp.status_code}")
        return []

def batch_fetch_corp_actions():
    cfg = load_stocks_config()
    tickers = cfg["underlyings"]
    start, end = cfg["date_range"]["from"], cfg["date_range"]["to"]

    base_out_dir = os.path.join(cfg["output_dir"], "corporate_actions")
    dividends_dir = os.path.join(base_out_dir, "dividends")
    splits_dir = os.path.join(base_out_dir, "splits")
    os.makedirs(dividends_dir, exist_ok=True)
    os.makedirs(splits_dir, exist_ok=True)

    for ticker in tickers:
        dividends = fetch_dividends(ticker, start, end)
        splits = fetch_splits(ticker, start, end)

        if dividends:
            pd.DataFrame(dividends).to_parquet(f"{dividends_dir}/{ticker}_dividends.parquet", index=False)
        else:
            logger.warning(f"{ticker}: no dividends data.")

        if splits:
            pd.DataFrame(splits).to_parquet(f"{splits_dir}/{ticker}_splits.parquet", index=False)
        else:
            logger.warning(f"{ticker}: no splits data.")

        logger.info(f"{ticker}: corporate actions saved.")

if __name__ == "__main__":
    batch_fetch_corp_actions()
