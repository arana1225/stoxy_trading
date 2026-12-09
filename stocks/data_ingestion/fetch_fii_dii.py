"""
NSE FII/DII Flow Fetcher (direct NSE API)
------------------------------------------
Fetches Foreign Institutional Investor (FII) and Domestic Institutional
Investor (DII) daily net buy/sell data directly from NSE India's public API
— no Apify dependency.

The original Apify actors tested against this account both failed:
  - aurumworks/nse-india-market-data fii_dii mode — FAILED status
    (Dataset.get_info AttributeError in actor, NSE API returned 404)
  - akash9078/indian-stocks-financial-data-scraper — broken on FREE plan
    (chargingManager.getChargeableEvents SDK error)

NSE's own public API (https://www.nseindia.com/api/fiidiiTradeReact) returns
the last ~20 trading days of FII+DII net flows with a simple cookie-refresh
handshake. This is the authoritative source used by NSE itself.

Usage
-----
    from stocks.data_ingestion.fetch_apify_fii_dii import (
        fetch_fii_dii_flows,
        batch_fetch_fii_dii,
    )
    df = fetch_fii_dii_flows()
    batch_fetch_fii_dii()

Output parquet: stocks/outputs/macro/fii_dii_flows.parquet

Columns:
    date                    — trading date
    fii_net_buy_cr          — FII net buy/sell crore INR (negative = net sell)
    dii_net_buy_cr          — DII net buy/sell crore INR
    fii_gross_buy_cr        — FII gross buy (crore INR)
    fii_gross_sell_cr       — FII gross sell (crore INR)
    dii_gross_buy_cr        — DII gross buy (crore INR)
    dii_gross_sell_cr       — DII gross sell (crore INR)
    fii_dii_combined_net_cr — FII + DII combined net
    source                  — "nse_direct"
    fetched_at              — UTC timestamp

Feature merge note
    Left-join fii_dii_flows.parquet on `date` with a 1-day lag into symbol
    feature frames to avoid lookahead bias. Column names in features should
    be prefixed `macro_fii_*`.
"""

import os
import logging
import time
from datetime import datetime, timezone
from typing import Optional

import requests
import pandas as pd

from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.fetch_fii_dii")

_NSE_HOME    = "https://www.nseindia.com"
_NSE_FII_URL = "https://www.nseindia.com/api/fiidiiTradeReact"
_OUTPUT_FILENAME = "fii_dii_flows.parquet"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":          "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer":         "https://www.nseindia.com/",
}


def _nse_session() -> requests.Session:
    """
    Create an HTTP session with NSE cookies.
    NSE requires a visit to the homepage first to set anti-bot cookies;
    the API endpoint works after that.
    """
    sess = requests.Session()
    try:
        sess.get(_NSE_HOME, headers=_HEADERS, timeout=10)
        time.sleep(0.5)
    except Exception as exc:
        logger.warning("[FII-DII] NSE homepage prefetch failed: %s", exc)
    return sess


def _parse_response(data: list) -> pd.DataFrame:
    """
    Convert NSE API list response to a clean DataFrame.

    NSE returns rows like:
      {"category": "FII/FPI", "date": "08-May-2026",
       "buyValue": "12345.67", "sellValue": "9876.54", "netValue": "2469.13"}
      {"category": "DII", "date": "08-May-2026", ...}
    """
    fii_by_date: dict = {}
    dii_by_date: dict = {}

    for item in data:
        cat  = (item.get("category") or "").upper()
        raw_date = item.get("date", "")
        try:
            date = pd.to_datetime(raw_date, dayfirst=True)
        except Exception:
            continue

        buy  = _to_float(item.get("buyValue"))
        sell = _to_float(item.get("sellValue"))
        net  = _to_float(item.get("netValue"))

        if "FII" in cat or "FPI" in cat:
            fii_by_date[date] = {"buy": buy, "sell": sell, "net": net}
        elif "DII" in cat:
            dii_by_date[date] = {"buy": buy, "sell": sell, "net": net}

    all_dates = sorted(set(fii_by_date) | set(dii_by_date))
    rows = []
    fetched_at = datetime.now(timezone.utc).isoformat()
    for d in all_dates:
        fii = fii_by_date.get(d, {})
        dii = dii_by_date.get(d, {})
        fii_net = fii.get("net")
        dii_net = dii.get("net")
        rows.append({
            "date":                   d,
            "fii_net_buy_cr":         fii_net,
            "dii_net_buy_cr":         dii_net,
            "fii_gross_buy_cr":       fii.get("buy"),
            "fii_gross_sell_cr":      fii.get("sell"),
            "dii_gross_buy_cr":       dii.get("buy"),
            "dii_gross_sell_cr":      dii.get("sell"),
            "fii_dii_combined_net_cr": (
                fii_net + dii_net
                if fii_net is not None and dii_net is not None
                else None
            ),
            "source":     "nse_direct",
            "fetched_at": fetched_at,
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    return df


def _to_float(val) -> Optional[float]:
    if val is None:
        return None
    try:
        return float(str(val).replace(",", ""))
    except (ValueError, TypeError):
        return None


def fetch_fii_dii_flows(
    *,
    session: Optional[requests.Session] = None,
) -> Optional[pd.DataFrame]:
    """
    Fetch FII/DII daily flows from NSE India public API.

    NSE returns the last ~20 trading days.
    Returns a DataFrame with one row per trading day, or None on failure.
    """
    sess = session or _nse_session()
    try:
        resp = sess.get(_NSE_FII_URL, headers=_HEADERS, timeout=15)
        if resp.status_code != 200:
            logger.warning("[FII-DII] NSE API returned HTTP %s", resp.status_code)
            return None
        data = resp.json()
        if not data:
            logger.warning("[FII-DII] NSE API returned empty response")
            return None

        df = _parse_response(data)
        if df.empty:
            logger.warning("[FII-DII] parsed 0 rows from %d items", len(data))
            return None

        logger.info(
            "[FII-DII] fetched %d trading days (latest: %s) — "
            "FII net=%.0f cr, DII net=%.0f cr",
            len(df),
            df["date"].iloc[-1].strftime("%Y-%m-%d"),
            df["fii_net_buy_cr"].iloc[-1] if df["fii_net_buy_cr"].iloc[-1] is not None else float("nan"),
            df["dii_net_buy_cr"].iloc[-1] if df["dii_net_buy_cr"].iloc[-1] is not None else float("nan"),
        )
        return df

    except Exception as exc:
        logger.warning("[FII-DII] fetch failed: %s", exc)
        return None


def batch_fetch_fii_dii(
    cfg: Optional[dict] = None,
) -> None:
    """
    Fetch FII/DII flows and append new rows to stocks/outputs/macro/fii_dii_flows.parquet.

    Deduplicates on date — daily runs only append genuinely new rows.
    """
    cfg = cfg or load_stocks_config()
    macro_dir = os.path.join(cfg["output_dir"], "macro")
    os.makedirs(macro_dir, exist_ok=True)
    out_path = os.path.join(macro_dir, _OUTPUT_FILENAME)

    new_df = fetch_fii_dii_flows()
    if new_df is None or new_df.empty:
        logger.warning("[FII-DII] nothing fetched — parquet unchanged")
        return

    if os.path.exists(out_path):
        try:
            existing = pd.read_parquet(out_path)
            existing["date"] = pd.to_datetime(existing["date"], errors="coerce")
            combined = (
                pd.concat([existing, new_df], ignore_index=True)
                .drop_duplicates(subset=["date"], keep="last")
                .sort_values("date")
                .reset_index(drop=True)
            )
            new_rows = len(combined) - len(existing)
            combined.to_parquet(out_path, index=False)
            logger.info("[FII-DII] appended %d new rows → %s (%d total)", new_rows, out_path, len(combined))
        except Exception as exc:
            logger.warning("[FII-DII] merge failed (%s) — overwriting", exc)
            new_df.to_parquet(out_path, index=False)
    else:
        new_df.to_parquet(out_path, index=False)
        logger.info("[FII-DII] created %s (%d rows)", out_path, len(new_df))


if __name__ == "__main__":
    batch_fetch_fii_dii()
