"""Screener.in fresh-dated statement row synthesis (Z02 refresh half).

yfinance truncates HDFCBANK.NS quarterly statements at 2025-06-30 (upstream
defect) and Finnhub returns nothing for it, so the freshness label
(fundamentals_age_days, driven by the latest STATEMENT-ROW date) stays ~350d
stale even though Screener.in has current data.

Fix: scrape Screener's latest quarter-end date and synthesize ONE fresh-dated
statement row tagged source='screener_direct' (never masquerading as yfinance),
carrying only the fields Screener actually provides. Guardrails pinned here:

  * the row's date is the real latest Screener quarter (not now());
  * it is appended only when FRESHER than the existing latest row;
  * an unparseable / missing quarter header yields NO synthetic row (never a
    bogus now()-dated row);
  * the synthetic row is unambiguously source-tagged screener_direct.

Hermetic — fixture HTML, temp parquet; no network.
"""
from __future__ import annotations

import pandas as pd
import pytest
from bs4 import BeautifulSoup

import stocks.data_ingestion.fetch_screener_fundamentals as sf


_QUARTERLY_HTML = """
<h2>Quarterly Results</h2>
<table><thead><tr>
  <th></th><th>Mar 2025</th><th>Jun 2025</th><th>Sep 2025</th><th>Dec 2025</th>
</tr></thead><tbody>
  <tr><td>Sales</td><td>100</td><td>110</td><td>120</td><td>130</td></tr>
</tbody></table>
"""


def test_extract_latest_quarter_date_parses_month_year():
    soup = BeautifulSoup(_QUARTERLY_HTML, "html.parser")
    d = sf._extract_latest_quarter_date(soup)
    # "Dec 2025" → quarter-end 2025-12-31.
    assert d == pd.Timestamp("2025-12-31").date()


def test_extract_latest_quarter_date_missing_table_returns_none():
    soup = BeautifulSoup("<h2>Profit & Loss</h2><table></table>", "html.parser")
    assert sf._extract_latest_quarter_date(soup) is None


def test_extract_latest_quarter_date_unparseable_header_returns_none():
    html = "<h2>Quarterly Results</h2><table><thead><tr><th></th><th>TTM</th></tr></thead></table>"
    soup = BeautifulSoup(html, "html.parser")
    assert sf._extract_latest_quarter_date(soup) is None


# --- merge_into_fundamentals(add_statement_row=True) --------------------------

def _existing_parquet(tmp_path, latest="2025-06-30"):
    path = tmp_path / "HDFCBANK_fundamentals.parquet"
    pd.DataFrame({
        "date": [pd.Timestamp("2025-03-31"), pd.Timestamp(latest)],
        "period": ["quarterly", "quarterly"],
        "source": ["yfinance", "yfinance"],
        "Net Interest Income": [90.0, 100.0],
    }).to_parquet(path, index=False)
    return path


def _screener_df(quarter_date):
    return pd.DataFrame([{
        "ticker": "HDFCBANK",
        "scrn_source": "screener_direct",
        "scrn_fetched_at": "2026-06-20T00:00:00+00:00",
        "scrn_pe": 15.8,
        "scrn_roe": 13.8,
        "scrn_latest_quarter_date": quarter_date,  # added by the fetcher
    }])


def test_appends_fresh_statement_row_when_newer(tmp_path):
    path = _existing_parquet(tmp_path, latest="2025-06-30")
    scrn = _screener_df("2025-12-31")

    sf.merge_into_fundamentals("HDFCBANK", scrn, str(tmp_path), add_statement_row=True)

    out = pd.read_parquet(path)
    latest = pd.to_datetime(out["date"]).max()
    assert latest == pd.Timestamp("2025-12-31"), "fresh Screener quarter must be appended as a dated row"
    new_row = out[pd.to_datetime(out["date"]) == latest].iloc[0]
    assert new_row["source"] == "screener_direct", "synthetic row must be source-tagged, not yfinance"


def test_does_not_append_when_not_newer(tmp_path):
    path = _existing_parquet(tmp_path, latest="2025-06-30")
    scrn = _screener_df("2025-06-30")  # same as existing latest

    before = len(pd.read_parquet(path))
    sf.merge_into_fundamentals("HDFCBANK", scrn, str(tmp_path), add_statement_row=True)
    after = pd.read_parquet(path)

    assert len(after) == before, "no synthetic row when Screener is not fresher"


def test_no_synthetic_row_when_quarter_date_missing(tmp_path):
    path = _existing_parquet(tmp_path, latest="2025-06-30")
    scrn = _screener_df(None)  # scrape failed to find a quarter date

    before = len(pd.read_parquet(path))
    sf.merge_into_fundamentals("HDFCBANK", scrn, str(tmp_path), add_statement_row=True)
    after = pd.read_parquet(path)

    assert len(after) == before, "missing quarter date must NOT produce a bogus row"
    # And scrn_ columns still merged onto existing rows (existing behavior preserved).
    assert "scrn_pe" in after.columns and after["scrn_pe"].iloc[0] == 15.8


def test_default_behavior_unchanged_no_statement_row(tmp_path):
    """Without add_statement_row, behavior is exactly the old scrn_-columns merge."""
    path = _existing_parquet(tmp_path, latest="2025-06-30")
    scrn = _screener_df("2025-12-31")

    before = len(pd.read_parquet(path))
    sf.merge_into_fundamentals("HDFCBANK", scrn, str(tmp_path))  # add_statement_row defaults False
    after = pd.read_parquet(path)

    assert len(after) == before
    assert after["scrn_pe"].iloc[0] == 15.8
