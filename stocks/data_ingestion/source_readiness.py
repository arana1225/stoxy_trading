import json
import os
from datetime import datetime, timezone
import xml.etree.ElementTree as ET

import pandas as pd
import requests
import yfinance as yf
from dotenv import load_dotenv

from core.config import get_universe
from core.logging_utils import setup_logging
from stocks.data_ingestion.bse_adapter import fetch_bse_historical_actions

load_dotenv()
logger = setup_logging("stocks.source_readiness")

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
NSE_CORPORATE_ACTIONS_FEED_URL = "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml"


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


def _probe_nse_insider_api(ticker: str) -> dict:
    result = {
        "ticker": ticker,
        "nse_official_insider_ok": False,
        "nse_official_insider_rows": 0,
    }
    session = requests.Session()
    try:
        session.get("https://www.nseindia.com",
                    headers=NSE_HEADERS, timeout=20)
        response = session.get(
            "https://www.nseindia.com/api/corporates-pit",
            params={
                "symbol": ticker,
                "from_date": "01-01-2025",
                "to_date": datetime.now(timezone.utc).strftime("%d-%m-%Y"),
            },
            headers=NSE_HEADERS,
            timeout=30,
        )
        if not response.ok:
            return result
        payload = response.json()
        rows = payload.get("data", []) or []
        result["nse_official_insider_rows"] = len(rows)
        result["nse_official_insider_ok"] = any(
            str(row.get("symbol", "")).upper() == ticker.upper() for row in rows
        )
    except Exception as exc:
        logger.warning("[%s] NSE insider API probe failed: %s", ticker, exc)
    return result


def _probe_nse_corporate_actions_feed(tickers: list[str]) -> dict:
    result = {
        "nse_official_corporate_actions_ok": False,
        "nse_official_corporate_actions_items": 0,
    }
    session = requests.Session()
    try:
        session.get("https://www.nseindia.com",
                    headers=NSE_HEADERS, timeout=20)
        response = session.get(
            NSE_CORPORATE_ACTIONS_FEED_URL,
            headers=NSE_HEADERS,
            timeout=30,
        )
        if not response.ok:
            return result
        root = ET.fromstring(response.content)
        items = root.findall(".//item")
        result["nse_official_corporate_actions_items"] = len(items)
        result["nse_official_corporate_actions_ok"] = len(items) > 0
    except Exception as exc:
        logger.warning("NSE corporate-actions feed probe failed: %s", exc)
    return result


def _probe_bse_corporate_actions() -> dict:
    result = {"bse_official_corporate_actions_ok": False}
    try:
        end = datetime.now(timezone.utc)
        start = pd.Timestamp(end) - pd.Timedelta(days=30)
        df = fetch_bse_historical_actions(start.to_pydatetime(), end)
        result["bse_official_corporate_actions_ok"] = not df.empty
    except Exception as exc:
        logger.warning("BSE corporate-actions probe failed: %s", exc)
    return result


def _probe_finnhub_news_symbol(ticker: str) -> dict:
    result = {
        "ticker": ticker,
        "finnhub_news_ok": False,
    }
    if not FINNHUB_API_KEY:
        return result
    try:
        response = requests.get(
            "https://finnhub.io/api/v1/company-news",
            params={
                "symbol": f"NSE:{ticker}",
                "from": "2026-03-01",
                "to": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "token": FINNHUB_API_KEY,
            },
            timeout=20,
        )
        if response.ok:
            result["finnhub_news_ok"] = isinstance(response.json(), list)
    except Exception as exc:
        logger.warning("[%s] Finnhub news probe failed: %s", ticker, exc)
    return result


def _probe_yfinance_symbol(ticker: str) -> dict:
    symbol = f"{ticker}.NS"
    result = {
        "ticker": ticker,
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
        "ticker": ticker,
        "finnhub_symbol": f"NSE:{ticker}",
        "finnhub_basic_financials_ok": False,
        "finnhub_dividends_ok": False,
        "finnhub_insider_ok": False,
    }
    if not FINNHUB_API_KEY:
        return result

    symbol = f"NSE:{ticker}"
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
                payload.get("metric") or payload.get("series")
            )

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


def _load_source_policy(cfg: dict) -> dict:
    defaults = {
        "sample_size": 5,
        "fundamentals": {
            "primary": "yfinance",
            "fallback": "finnhub",
            "require_primary_ready": False,
        },
        "corporate_actions": {
            "primary": "nse_official",
            "fallback": "bse_official",
            "require_primary_ready": False,
        },
        "insider_transactions": {
            "primary": "nse_official",
            "fallback": "finnhub",
            "require_primary_ready": False,
        },
        "prices_validation": {
            "primary": "zerodha",
            "require_primary_ready": False,
        },
    }
    return {**defaults, **(cfg.get("data_sources") or {})}


def _domain_summary(counts: dict, nse_status: dict, policy: dict, sample_size: int) -> dict:
    insider_primary_ready = (
        counts.get("nse_official_insider_ok", 0) > 0
        if policy.get("insider_transactions", {}).get("primary") == "nse_official"
        else counts.get("finnhub_insider_ok", 0) > 0
    )
    fundamentals_primary_ready = (
        counts.get("yf_quarterly_financials_ok", 0) > 0
        if policy.get("fundamentals", {}).get("primary") == "yfinance"
        else counts.get("finnhub_basic_financials_ok", 0) > 0
    )
    domains = {
        "corporate_actions": {
            "primary": policy.get("corporate_actions", {}).get("primary"),
            "primary_ready": (
                counts.get("nse_official_corporate_actions_ok", 0) > 0
                if policy.get("corporate_actions", {}).get("primary") == "nse_official"
                else counts.get("bse_official_corporate_actions_ok", 0) > 0
            ),
            "fallback": policy.get("corporate_actions", {}).get("fallback"),
            "fallback_ready": (
                counts.get("bse_official_corporate_actions_ok", 0) > 0
                if policy.get("corporate_actions", {}).get("fallback") == "bse_official"
                else False
            ),
            "sample_hits": (
                counts.get("nse_official_corporate_actions_ok", 0)
                if policy.get("corporate_actions", {}).get("primary") == "nse_official"
                else counts.get("bse_official_corporate_actions_ok", 0)
            ),
            "sample_size": sample_size,
        },
        "news_sentiment": {
            "primary": policy.get("news_sentiment", {}).get("primary"),
            "primary_ready": counts.get("finnhub_news_ok", 0) > 0,
            "fallback": policy.get("news_sentiment", {}).get("fallback"),
            "fallback_ready": nse_status.get("nse_rss_ok", False),
            "sample_hits": counts.get("finnhub_news_ok", 0),
            "sample_size": sample_size,
        },
        "fundamentals": {
            "primary": policy.get("fundamentals", {}).get("primary"),
            "primary_ready": fundamentals_primary_ready,
            "fallback": policy.get("fundamentals", {}).get("fallback"),
            "fallback_ready": (
                counts.get("yf_quarterly_financials_ok", 0) > 0
                if policy.get("fundamentals", {}).get("fallback") == "yfinance"
                else counts.get("finnhub_basic_financials_ok", 0) > 0
            ),
            "sample_hits": (
                counts.get("finnhub_basic_financials_ok", 0)
                if policy.get("fundamentals", {}).get("primary") == "finnhub"
                else counts.get("yf_quarterly_financials_ok", 0)
            ),
            "sample_size": sample_size,
        },
        "insider_transactions": {
            "primary": policy.get("insider_transactions", {}).get("primary"),
            "primary_ready": insider_primary_ready,
            "primary_probe_ok": insider_primary_ready,
            "fallback": policy.get("insider_transactions", {}).get("fallback"),
            "fallback_ready": counts.get("finnhub_insider_ok", 0) > 0,
            "sample_hits": counts.get("nse_official_insider_ok", 0),
            "sample_size": sample_size,
        },
    }
    return domains


def build_source_readiness_report(cfg: dict, output_dir: str | None = None, sample_tickers: list[str] | None = None) -> dict:
    policy = _load_source_policy(cfg)
    tickers = sample_tickers or get_universe(cfg)[
        : policy.get("sample_size", 5)]
    nse_status = {}
    for name, url in NSE_URLS.items():
        nse_status.update(_probe_nse_page(name, url))
    nse_corporate_actions_status = _probe_nse_corporate_actions_feed(tickers)
    bse_corporate_actions_status = _probe_bse_corporate_actions()

    rows = []
    for ticker in tickers:
        row = {"ticker": ticker}
        row.update(_probe_yfinance_symbol(ticker))
        row.update(_probe_finnhub_symbol(ticker))
        row.update(_probe_finnhub_news_symbol(ticker))
        row.update(_probe_nse_insider_api(ticker))
        row.update(nse_corporate_actions_status)
        row.update(bse_corporate_actions_status)
        row.update(nse_status)
        rows.append(row)

    results_df = pd.DataFrame(rows)
    counts = {}
    for column in [
        "yf_price_ok",
        "yf_actions_ok",
        "yf_quarterly_financials_ok",
        "finnhub_basic_financials_ok",
        "finnhub_dividends_ok",
        "finnhub_insider_ok",
        "nse_official_corporate_actions_ok",
        "bse_official_corporate_actions_ok",
        "nse_official_insider_ok",
        "finnhub_news_ok",
    ]:
        if column in results_df.columns:
            counts[column] = int(
                results_df[column].fillna(False).astype(int).sum())

    domains = _domain_summary(counts, nse_status, policy, len(tickers))
    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sample_tickers": tickers,
        "counts": counts,
        "nse_status": nse_status,
        "policy": policy,
        "domains": domains,
    }

    target_dir = output_dir or os.path.join(
        cfg["output_dir"], "source_readiness")
    os.makedirs(target_dir, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    results_df.to_csv(os.path.join(
        target_dir, f"source_readiness_{timestamp}.csv"), index=False)
    with open(os.path.join(target_dir, f"source_readiness_{timestamp}.json"), "w") as handle:
        json.dump(report, handle, indent=2)
    return report


def ensure_source_readiness(cfg: dict, logger_override=None) -> dict:
    active_logger = logger_override or logger
    report = build_source_readiness_report(cfg)
    policy = report["policy"]

    blockers = []
    for domain, settings in policy.items():
        if domain == "sample_size":
            continue
        domain_report = report["domains"].get(domain)
        if domain_report is None:
            continue
        if settings.get("require_primary_ready") and not domain_report["primary_ready"]:
            blockers.append(
                f"{domain}: primary source '{domain_report['primary']}' is not ready"
            )

    if blockers:
        raise RuntimeError("Source readiness failed: " + "; ".join(blockers))

    for domain, domain_report in report["domains"].items():
        active_logger.info(
            "Source plan for %s -> primary=%s (ready=%s), fallback=%s (ready=%s)",
            domain,
            domain_report["primary"],
            domain_report["primary_ready"],
            domain_report["fallback"],
            domain_report["fallback_ready"],
        )

    return report
