"""
Screener.in Fundamentals Fetcher (direct HTTP scrape)
------------------------------------------------------
Fetches ROCE, promoter holding %, 3-year revenue/profit CAGR, and other
Screener.in-exclusive metrics for NSE stocks directly — no Apify dependency.

The original Apify actors tested against this account:
  - akash9078/indian-stocks-financial-data-scraper — broken (chargingManager
    SDK error on FREE plan, 0 results returned)
  - aurumworks/nse-india-market-data fii_dii mode — broken (Dataset.get_info
    AttributeError, actor FAILED status)

Both actors are replaced with direct HTTP calls to Screener.in and the NSE API.

Usage
-----
    from stocks.data_ingestion.fetch_apify_fundamentals import (
        fetch_screener_fundamentals,
        batch_fetch_screener_fundamentals,
    )
    df = fetch_screener_fundamentals("TCS")
    batch_fetch_screener_fundamentals()

Output columns merged into *_fundamentals.parquet:
    scrn_roce               — Return on Capital Employed (%) latest annual
    scrn_roe                — Return on Equity (%) latest annual (from Screener)
    scrn_promoter_holding_pct — Promoter shareholding % (latest quarter)
    scrn_pe                 — Price/Earnings ratio (latest)
    scrn_pb                 — Price/Book ratio (latest)
    scrn_revenue_cagr_3y    — 3-year revenue CAGR computed from P&L table
    scrn_profit_cagr_3y     — 3-year net profit CAGR computed from P&L table
    scrn_source             — "screener_direct"
    scrn_fetched_at         — UTC timestamp of fetch
"""

import os
import logging
import re
import time
from datetime import datetime, timezone
from typing import Optional

import requests
import pandas as pd
import numpy as np
from bs4 import BeautifulSoup

from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging
from stocks.data_ingestion.http_util import polite_get

logger = setup_logging("stocks.fetch_screener_fundamentals")

_BASE_URL     = "https://www.screener.in/company/{symbol}/consolidated/"
_HEADERS      = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}
_REQUEST_DELAY_S = 1.5   # polite crawl delay between symbols


def _parse_number(text: str) -> Optional[float]:
    """Strip ₹, commas, % and convert to float. Returns None on failure."""
    if not text:
        return None
    cleaned = re.sub(r"[₹,%\s]", "", text.replace(",", ""))
    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_top_ratios(soup: BeautifulSoup) -> dict:
    """Parse the #top-ratios list for ROCE, ROE, PE, PB."""
    result = {}
    for li in soup.select("#top-ratios li"):
        name_el = li.select_one(".name")
        val_el  = li.select_one(".value, .number")
        if not name_el or not val_el:
            continue
        name = name_el.get_text(strip=True).lower()
        val  = val_el.get_text(strip=True)
        if "roce" in name:
            result["scrn_roce"] = _parse_number(val)
        elif "roe" in name:
            result["scrn_roe"] = _parse_number(val)
        elif "stock p/e" in name or "p/e" in name:
            result["scrn_pe"] = _parse_number(val)
        elif "book value" in name:
            # Book value alone; PB needs price — skip PB for now
            pass
    return result


# Bank-specific ratios (B05). Populated only for lenders — Screener shows these
# on bank pages (NIM/CASA in #top-ratios, NPA/CAR in the "Ratios" section table).
# Order matters: more specific patterns first so "Net NPA" isn't caught by "NPA".
_BANK_RATIO_PATTERNS = [
    ("scrn_net_npa", re.compile(r"net\s+npa", re.I)),
    ("scrn_gross_npa", re.compile(r"gross\s+npa", re.I)),
    ("scrn_nim", re.compile(r"net\s+interest\s+margin|\bnim\b", re.I)),
    ("scrn_car", re.compile(r"capital\s+adequacy|\bcrar\b", re.I)),
    ("scrn_casa", re.compile(r"\bcasa\b", re.I)),
]


def _latest_numeric_in_row(cells) -> Optional[float]:
    """Rightmost (most recent) parseable number across a table row's value cells."""
    nums = [_parse_number(c.get_text(strip=True)) for c in cells[1:]]
    nums = [n for n in nums if n is not None]
    return nums[-1] if nums else None


def _page_is_bank(soup: BeautifulSoup) -> bool:
    """True when the page carries bank asset-quality rows (even if their VALUES are
    blank on the consolidated view). Used to decide whether to fetch the standalone
    page, where banks actually report Gross/Net NPA."""
    return soup.find(string=re.compile(r"gross\s+npa", re.I)) is not None


def _extract_bank_ratios(soup: BeautifulSoup) -> dict:
    """Extract bank ratios (Gross NPA / Net NPA — and NIM / CAR / CASA if a future
    source provides them) for a bank, or {} if absent/blank.

    Reality check (validated against live Screener 2026-06-21): the STANDALONE page
    exposes real Gross NPA % / Net NPA %; the consolidated page lists the labels but
    BLANKS the values for anonymous users. Screener's "Financing Margin %" is NOT a
    usable NIM (it goes negative for banks) so it is deliberately NOT mapped. CAR and
    CASA are absent from Screener entirely. Blank/garbage cells parse to None and are
    skipped, so this never surfaces a junk value.

    Scans the #top-ratios list and every section table, taking the latest column.
    """
    result: dict = {}

    for li in soup.select("#top-ratios li"):
        name_el = li.select_one(".name")
        val_el = li.select_one(".value, .number")
        if not name_el or not val_el:
            continue
        name = name_el.get_text(strip=True)
        for key, pat in _BANK_RATIO_PATTERNS:
            if key not in result and pat.search(name):
                num = _parse_number(val_el.get_text(strip=True))
                if num is not None:
                    result[key] = round(num, 2)

    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            if len(cells) < 2:
                continue
            label = cells[0].get_text(strip=True)
            if not label:
                continue
            for key, pat in _BANK_RATIO_PATTERNS:
                if key in result:
                    continue
                if pat.search(label):
                    num = _latest_numeric_in_row(cells)
                    if num is not None:
                        result[key] = round(num, 2)

    return result


def _extract_promoter_holding(soup: BeautifulSoup) -> Optional[float]:
    """Return latest promoter holding % from the shareholding table."""
    sh_h2 = soup.find("h2", string="Shareholding Pattern")
    if not sh_h2:
        return None
    table = sh_h2.find_next("table")
    if not table:
        return None
    for row in table.find_all("tr"):
        cells = row.find_all(["td", "th"])
        if not cells:
            continue
        label = cells[0].get_text(strip=True).lower()
        if "promoter" in label:
            # last non-empty cell = most recent quarter
            vals = [c.get_text(strip=True) for c in cells[1:] if c.get_text(strip=True)]
            if vals:
                # strip trailing "+" expand button text
                raw = re.sub(r"[+\s]", "", vals[-1])
                return _parse_number(raw)
    return None


def _quarter_end(label: str):
    """Parse a Screener quarter header like 'Jun 2025' → quarter-end date.

    Screener column headers are month-year labels for the quarter-END month
    (Mar/Jun/Sep/Dec). Returns a datetime.date, or None if not parseable
    (e.g. 'TTM', blank). Never guesses a date for an unrecognisable header.
    """
    import calendar
    from datetime import date as _date

    label = (label or "").strip()
    m = re.match(r"^([A-Za-z]{3,9})\s+(\d{4})$", label)
    if not m:
        return None
    mon_name, year = m.group(1)[:3].title(), int(m.group(2))
    months = {calendar.month_abbr[i]: i for i in range(1, 13)}
    month = months.get(mon_name)
    if month is None:
        return None
    last_day = calendar.monthrange(year, month)[1]
    return _date(year, month, last_day)


def _extract_latest_quarter_date(soup: BeautifulSoup):
    """Latest quarter-end date from the Quarterly Results table headers, or None."""
    qr_h2 = soup.find("h2", string="Quarterly Results")
    if not qr_h2:
        return None
    table = qr_h2.find_next("table")
    if not table:
        return None
    head = table.find("thead") or table
    header_cells = head.find_all(["th", "td"])
    dates = [d for d in (_quarter_end(c.get_text(strip=True)) for c in header_cells) if d]
    return max(dates) if dates else None


def _compute_cagr(values: list, years: int) -> Optional[float]:
    """
    Compute CAGR from a list of annual values (oldest → newest).
    Returns None if insufficient data or any value is zero/negative.
    """
    if len(values) < years + 1:
        return None
    start = values[-(years + 1)]
    end   = values[-1]
    if start is None or end is None or start <= 0 or end <= 0:
        return None
    return ((end / start) ** (1.0 / years) - 1) * 100


def _extract_pl_cagr(soup: BeautifulSoup) -> dict:
    """
    Extract 3-year Sales and Net Profit CAGR from the Profit & Loss table.
    Parses annual columns; takes the last 4 values (3 years of growth).
    """
    result = {}
    pl_h2 = soup.find("h2", string="Profit & Loss")
    if not pl_h2:
        return result
    table = pl_h2.find_next("table")
    if not table:
        return result

    for row in table.find_all("tr"):
        cells = row.find_all(["td", "th"])
        if not cells:
            continue
        label = cells[0].get_text(strip=True).lower().rstrip(" +")
        if label in ("sales", "revenue"):
            vals = []
            for c in cells[1:]:
                v = _parse_number(c.get_text(strip=True))
                if v is not None:
                    vals.append(v)
            cagr = _compute_cagr(vals, 3)
            if cagr is not None:
                result["scrn_revenue_cagr_3y"] = round(cagr, 2)
        elif label in ("net profit", "profit after tax", "pat"):
            vals = []
            for c in cells[1:]:
                v = _parse_number(c.get_text(strip=True))
                if v is not None:
                    vals.append(v)
            cagr = _compute_cagr(vals, 3)
            if cagr is not None:
                result["scrn_profit_cagr_3y"] = round(cagr, 2)
    return result


def fetch_screener_fundamentals(
    ticker: str,
    *,
    session: Optional[requests.Session] = None,
) -> Optional[pd.DataFrame]:
    """
    Scrape Screener.in for a single NSE ticker.

    Returns a single-row DataFrame with scrn_* columns, or None on failure.
    The caller should call time.sleep(_REQUEST_DELAY_S) between symbols to
    be a polite crawler; batch_fetch_screener_fundamentals() does this automatically.
    """
    url = _BASE_URL.format(symbol=ticker)
    sess = session or requests.Session()
    try:
        # polite_get retries Screener's aggressive throttling (429/timeout) with
        # exponential backoff instead of failing on the first block.
        resp = polite_get(sess, url, headers=_HEADERS, timeout=15)
        if resp.status_code == 404:
            # Try standalone (non-consolidated) URL
            url_standalone = f"https://www.screener.in/company/{ticker}/"
            resp = polite_get(sess, url_standalone, headers=_HEADERS, timeout=15)
        if resp.status_code != 200:
            logger.warning("[SCREENER] %s: HTTP %s", ticker, resp.status_code)
            return None

        soup = BeautifulSoup(resp.text, "html.parser")

        row: dict = {
            "ticker":         ticker,
            "scrn_source":    "screener_direct",
            "scrn_fetched_at": datetime.now(timezone.utc).isoformat(),
        }
        row.update(_extract_top_ratios(soup))
        # Bank-specific ratios (B05) — empty dict for non-lenders. Banks list NPA on
        # the consolidated page but blank its values; the real numbers are on the
        # STANDALONE page, so for a bank we fetch that once and read NPA from it.
        bank_ratios = _extract_bank_ratios(soup)
        if not bank_ratios and _page_is_bank(soup):
            bank_ratios = _fetch_standalone_bank_ratios(ticker, sess)
        row.update(bank_ratios)
        promoter = _extract_promoter_holding(soup)
        if promoter is not None:
            row["scrn_promoter_holding_pct"] = round(promoter, 2)
        row.update(_extract_pl_cagr(soup))
        # Latest reported quarter-end — used to synthesise a fresh-dated statement
        # row when yfinance's statements are truncated for this ticker.
        latest_q = _extract_latest_quarter_date(soup)
        row["scrn_latest_quarter_date"] = latest_q.isoformat() if latest_q else None

        logger.info(
            "[SCREENER] %s: ROCE=%.1f%%, ROE=%.1f%%, promoter=%.1f%%, "
            "rev_cagr_3y=%.1f%%, profit_cagr_3y=%.1f%%",
            ticker,
            row.get("scrn_roce") or float("nan"),
            row.get("scrn_roe") or float("nan"),
            row.get("scrn_promoter_holding_pct") or float("nan"),
            row.get("scrn_revenue_cagr_3y") or float("nan"),
            row.get("scrn_profit_cagr_3y") or float("nan"),
        )
        return pd.DataFrame([row])

    except Exception as exc:
        logger.warning("[SCREENER] %s: failed — %s", ticker, exc)
        return None


def _fetch_standalone_bank_ratios(ticker: str, session: requests.Session) -> dict:
    """Fetch Gross/Net NPA from the STANDALONE Screener page (banks report asset
    quality there, not on consolidated). One polite request; {} on any failure."""
    url = f"https://www.screener.in/company/{ticker}/"
    try:
        time.sleep(_REQUEST_DELAY_S)  # polite: this is a second request for the symbol
        resp = polite_get(session, url, headers=_HEADERS, timeout=15)
        if resp.status_code != 200:
            return {}
        return _extract_bank_ratios(BeautifulSoup(resp.text, "html.parser"))
    except Exception as exc:  # noqa: BLE001
        logger.debug("[SCREENER] %s: standalone bank-ratio fetch failed — %s", ticker, exc)
        return {}


def merge_into_fundamentals(
    ticker: str,
    screener_df: pd.DataFrame,
    output_dir: str,
    add_statement_row: bool = False,
) -> None:
    """
    Merge Screener.in columns into an existing *_fundamentals.parquet.
    New scrn_* columns are added (or updated); nothing else is touched.

    When ``add_statement_row`` is True and Screener reports a quarter
    (scrn_latest_quarter_date) FRESHER than the file's latest statement row, also
    append one synthetic statement row dated at that quarter, tagged
    source='screener_direct'. This refreshes fundamentals_age_days for tickers
    whose statement source (yfinance) is silently truncated — without ever
    masquerading as yfinance, and never writing a bogus now()-dated row.
    """
    path = os.path.join(output_dir, f"{ticker}_fundamentals.parquet")
    scrn_cols = [c for c in screener_df.columns if c.startswith("scrn_")]
    if not os.path.exists(path):
        screener_df.to_parquet(path, index=False)
        logger.info("[SCREENER] %s: saved to new parquet %s", ticker, path)
        return

    try:
        existing = pd.read_parquet(path)
        for col in scrn_cols:
            existing[col] = screener_df[col].iloc[0]

        if add_statement_row:
            existing = _maybe_append_statement_row(ticker, existing, screener_df)

        existing.to_parquet(path, index=False)
        logger.info("[SCREENER] %s: merged %d scrn_ columns into %s", ticker, len(scrn_cols), path)
    except Exception as exc:
        logger.warning("[SCREENER] %s: merge failed — %s", ticker, exc)


def _maybe_append_statement_row(
    ticker: str,
    existing: pd.DataFrame,
    screener_df: pd.DataFrame,
) -> pd.DataFrame:
    """Append a screener_direct-tagged statement row iff Screener is fresher."""
    q_raw = screener_df.get("scrn_latest_quarter_date")
    q_val = q_raw.iloc[0] if q_raw is not None and len(q_raw) else None
    if not q_val:
        return existing  # no parseable quarter → never fabricate a date

    q_date = pd.to_datetime(q_val, errors="coerce")
    if pd.isna(q_date):
        return existing

    if "date" in existing.columns and len(existing):
        latest = pd.to_datetime(existing["date"], errors="coerce").max()
        if pd.notna(latest) and q_date <= latest:
            return existing  # not fresher than what we already have

    new_row = {col: pd.NA for col in existing.columns}
    new_row["date"] = q_date
    if "period" in existing.columns:
        new_row["period"] = "quarterly"
    if "source" in existing.columns:
        new_row["source"] = "screener_direct"
    if "ticker" in existing.columns:
        new_row["ticker"] = ticker
    # Carry the scrn_* values onto the synthetic row too (self-consistent).
    for col in (c for c in screener_df.columns if c.startswith("scrn_")):
        if col in existing.columns:
            new_row[col] = screener_df[col].iloc[0]

    logger.info(
        "[SCREENER] %s: synthesising fresh statement row dated %s (source=screener_direct)",
        ticker, q_date.date(),
    )
    return pd.concat([existing, pd.DataFrame([new_row])], ignore_index=True)


def batch_fetch_screener_fundamentals(
    cfg: Optional[dict] = None,
    *,
    symbols: Optional[list] = None,
) -> None:
    """
    Scrape and merge Screener.in data for the NIFTY50 universe.

    Polite crawl: 1.5s delay between symbols (~75s for 50 symbols).
    """
    cfg = cfg or load_stocks_config()
    tickers = symbols or get_universe(cfg)
    out_dir = os.path.join(cfg["output_dir"], "fundamentals")
    os.makedirs(out_dir, exist_ok=True)

    sess = requests.Session()
    ok, failed = 0, 0
    for i, ticker in enumerate(tickers):
        if i > 0:
            time.sleep(_REQUEST_DELAY_S)
        df = fetch_screener_fundamentals(ticker, session=sess)
        if df is not None and not df.empty:
            merge_into_fundamentals(ticker, df, out_dir)
            ok += 1
        else:
            failed += 1

    logger.info("[SCREENER] batch complete — %d ok, %d failed/skipped", ok, failed)


if __name__ == "__main__":
    batch_fetch_screener_fundamentals()
