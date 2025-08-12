import os
import requests
import pandas as pd
from core.config import load_stocks_config
from dotenv import load_dotenv
from core.logging_utils import setup_logging

load_dotenv()
logger = setup_logging("stocks.fetch_insider_transactions")

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY")

def fetch_insider_transactions(ticker, start, end):
    url = f"https://finnhub.io/api/v1/stock/insider-transactions?symbol={ticker}&from={start}&to={end}&token={FINNHUB_API_KEY}"
    resp = requests.get(url)
    if resp.status_code != 200:
        logger.warning(f"{ticker}: Finnhub insider API returned status {resp.status_code}")
        return []
    try:
        json_data = resp.json()
        return json_data.get("data", [])
    except Exception as e:
        logger.warning(f"{ticker}: Finnhub insider API did not return JSON: {e}")
        return []

def batch_fetch_insider_transactions():
    cfg = load_stocks_config()
    tickers = cfg["underlyings"]
    start, end = cfg["date_range"]["from"], cfg["date_range"]["to"]

    out_dir = os.path.join(cfg["output_dir"], "insider_transactions")
    os.makedirs(out_dir, exist_ok=True)

    for ticker in tickers:
        insider_data = fetch_insider_transactions(ticker, start, end)
        if not insider_data:
            logger.warning(f"{ticker}: no insider transactions data.")
        pd.DataFrame(insider_data).to_parquet(f"{out_dir}/{ticker}_insiders.parquet", index=False)
        logger.info(f"{ticker}: insider transactions saved.")

