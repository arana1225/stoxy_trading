#!/usr/bin/env python3

from core.logging_utils import setup_logging
from core.config import load_stocks_config
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


load_dotenv()
logger = setup_logging("stocks.validate_sources")

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY")
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "text/html,application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
NSE_URLS = {
    "corporate_actions": "https://www.nseindia.com/companies-listing/corporate-filings-actions",
    "insider_trading": "https://www.nseindia.com/companies-listing/corporate-filings-insider-trading",
}


def _bool_to_score(value: bool) -> int:
    return 1 if value else 0


def _probe_nse_page(name: str, url: str) -> dict:
    session = requests.Session()
    try:
        session.get("https://www.nseindia.com",
                    headers=NSE_HEADERS, timeout=20)
        response = session.get(url, headers=NSE_HEADERS, timeout=20)
        ok = response.status_code == 200 and len(response.text) > 1000
        return {
            f"nse_{name}_ok": ok,
            f"nse_{name}_status": response.status_code,
        }
    except Exception as exc:
        logger.warning("NSE %s probe failed: %s", name, exc)
        return {
            f"nse_{name}_ok": False,
            f"nse_{name}_status": "error",
        }


def _probe_yfinance_symbol(ticker: str) -> dict:
    symbol = f"{ticker}.NS"
    result = {
        "yf_symbol": symbol,
        "yf_price_ok": False,
        "yf_actions_ok": False,
        "yf_quarterly_financials_ok": False,
    }
    try:
        stock = yf.Ticker(symbol)
        history = stock.history(period="3mo", interval="1d", auto_adjust=False)
        result["yf_price_ok"] = not history.empty

        actions = stock.actions
        result["yf_actions_ok"] = actions is not None and not actions.empty

        quarterly_financials = getattr(stock, "quarterly_financials", None)
        result["yf_quarterly_financials_ok"] = (
            quarterly_financials is not None and not quarterly_financials.empty
        )
    except Exception as exc:
        logger.warning("[%s] yfinance probe failed: %s", ticker, exc)
    return result


def _probe_finnhub_symbol(ticker: str) -> dict:
    result = {
        "finnhub_symbol": f"{ticker}.NS",
        "finnhub_basic_financials_ok": False,
        "finnhub_dividends_ok": False,
        "finnhub_insider_ok": False,
    }
    if not FINNHUB_API_KEY:
        return result

    symbol = f"{ticker}.NS"
    try:
        metrics_resp = requests.get(
            "https://finnhub.io/api/v1/stock/metric",
            params={"symbol": symbol, "metric": "all",
                    "token": FINNHUB_API_KEY},
            timeout=20,
        )
        if metrics_resp.ok:
            payload = metrics_resp.json()
            result["finnhub_basic_financials_ok"] = bool(
                payload.get("metric") or payload.get("series"))

        dividends_resp = requests.get(
            "https://finnhub.io/api/v1/stock/dividend2",
            params={"symbol": symbol, "token": FINNHUB_API_KEY},
            timeout=20,
        )
        if dividends_resp.ok:
            payload = dividends_resp.json()
            result["finnhub_dividends_ok"] = bool(payload.get("data"))

        insider_resp = requests.get(
            "https://finnhub.io/api/v1/stock/insider-transactions",
            params={"symbol": symbol, "limit": 10, "token": FINNHUB_API_KEY},
            timeout=20,
        )
        if insider_resp.ok:
            payload = insider_resp.json()
            result["finnhub_insider_ok"] = bool(payload.get("data"))
    except Exception as exc:
        logger.warning("[%s] Finnhub probe failed: %s", ticker, exc)
    return result


def _summarize(df: pd.DataFrame) -> dict:
    numeric_columns = [
        "yf_price_ok",
        "yf_actions_ok",
        "yf_quarterly_financials_ok",
        "finnhub_basic_financials_ok",
        "finnhub_dividends_ok",
        "finnhub_insider_ok",
    ]
    counts = {column: int(df[column].sum())
              for column in numeric_columns if column in df.columns}
    recommendation = {
        "price_source": "zerodha",
        "fundamentals": "yfinance" if counts.get("yf_quarterly_financials_ok", 0) >= counts.get("finnhub_basic_financials_ok", 0) else "finnhub",
        "corporate_actions": "nse_official_if_adapter_ready_else_yfinance",
        "insider": "finnhub_fallback_validate_official_nse_adapter",
    }
    return {"counts": counts, "recommendation": recommendation}


def main():
    parser = argparse.ArgumentParser(
        description="Validate data sources for a list of tickers.")
    parser.add_argument("--tickers", nargs="+",
                        help="A list of tickers to check.")
    parser.add_argument("--limit", type=int, default=5,
                        help="Number of configured tickers to validate when --tickers is omitted.")
    args = parser.parse_args()

    if args.tickers:
        tickers_to_check = args.tickers
    else:
        cfg = load_stocks_config()
        tickers_to_check = cfg.get("underlyings", [])[:args.limit]

    logger.info("Starting data source validation for: %s",
                ", ".join(tickers_to_check))

    nse_status = {}
    for name, url in NSE_URLS.items():
        nse_status.update(_probe_nse_page(name, url))

    results = []
    for ticker in tickers_to_check:
        row = {"ticker": ticker}
        row.update(_probe_yfinance_symbol(ticker))
        row.update(_probe_finnhub_symbol(ticker))
        row.update(nse_status)
        for key, value in list(row.items()):
            if isinstance(value, bool):
                row[key] = _bool_to_score(value)
        results.append(row)

    results_df = pd.DataFrame(results)
    summary = _summarize(results_df)

    output_dir = PROJECT_ROOT / "stocks" / "outputs" / "source_validation"
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    csv_path = output_dir / f"source_validation_{timestamp}.csv"
    json_path = output_dir / f"source_validation_{timestamp}.json"
    results_df.to_csv(csv_path, index=False)
    json_path.write_text(json.dumps(summary, indent=2))

    print("\n--- Validation Results ---")
    print(results_df)
    print("------------------------\n")
    print("Summary:")
    print(json.dumps(summary, indent=2))
    print(f"Saved CSV report to {csv_path}")
    print(f"Saved summary report to {json_path}")


if __name__ == "__main__":
    main()
