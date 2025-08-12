import os
import requests
import pandas as pd
from core.config import load_stocks_config
from dotenv import load_dotenv
from core.logging_utils import setup_logging

load_dotenv()
logger = setup_logging("stocks.fetch_fundamentals")

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY")

def fetch_fundamentals_quarterly(ticker, start, end):
    """
    Fetch quarterly fundamentals (income statement, balance sheet, cash flow) for a ticker
    between start and end date, from Finnhub.
    Returns merged dataframe.
    """
    dfs = []
    for report_type in ["ic", "bs", "cf"]:  # income, balance sheet, cashflow
        url = (
            f"https://finnhub.io/api/v1/stock/financials?"
            f"symbol={ticker}&statement={report_type}&freq=quarterly&token={FINNHUB_API_KEY}"
        )
        resp = requests.get(url).json()
        data = resp.get("financials", [])
        if not data:
            logger.warning(f"{ticker}: No {report_type} data.")
            continue
        df = pd.DataFrame(data)
        df["report_type"] = report_type
        dfs.append(df)
    if not dfs:
        return None

    df_all = pd.concat(dfs, axis=0, ignore_index=True)
    # Convert date fields, filter by your window
    df_all["date"] = pd.to_datetime(df_all["date"], errors="coerce")
    df_all = df_all.dropna(subset=["date"])
    df_all = df_all[(df_all["date"] >= pd.to_datetime(start)) & (df_all["date"] <= pd.to_datetime(end))]
    df_all["ticker"] = ticker
    return df_all

def fetch_and_save_fundamentals(ticker, output_dir, start, end):
    df = fetch_fundamentals_quarterly(ticker, start, end)
    if df is not None and not df.empty:
        path = f"{output_dir}/{ticker}_fundamentals.parquet"
        df.to_parquet(path, index=False)
        logger.info(f"{ticker}: fundamentals saved to {path}")
    else:
        logger.warning(f"{ticker}: no fundamentals data in window.")

def batch_fetch_fundamentals():
    cfg = load_stocks_config()
    tickers = cfg["underlyings"]
    out_dir = os.path.join(cfg["output_dir"], "fundamentals")
    os.makedirs(out_dir, exist_ok=True)
    start = cfg["date_range"]["from"]
    end = cfg["date_range"]["to"]
    for ticker in tickers:
        fetch_and_save_fundamentals(ticker, out_dir, start, end)

if __name__ == "__main__":
    batch_fetch_fundamentals()
