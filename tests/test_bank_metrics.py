"""B05 — bank-specific metrics (NIM / NPA / CAR / CASA).

Benchmark gap B05: "ICICI vs HDFC, fundamentally stronger?" — Stoxy showed only
P/E + ROE while Perplexity surfaced NIM, capital adequacy, and NPA. The fix is to
(1) scrape bank ratios from Screener, (2) surface them in the digest, and
(3) compare banks on the metrics that actually matter for lenders (where D/E is
meaningless).

These tests are deterministic — the Screener extractor runs against a synthetic
HTML fixture shaped like a real Screener bank page (the live scrape is an ops
step), and the digest/comparison paths run against synthetic frames.
"""
from __future__ import annotations

import pandas as pd
import pytest

pytestmark = [pytest.mark.contract]


# Synthetic Screener bank page: #top-ratios li for CASA, plus a "Ratios" section
# table carrying NIM / Gross NPA / Net NPA / Capital Adequacy across year columns.
_BANK_HTML = """
<html><body>
  <ul id="top-ratios">
    <li><span class="name">ROE</span><span class="number">16.2</span> <span>%</span></li>
    <li><span class="name">CASA %</span><span class="number">38.4</span> <span>%</span></li>
  </ul>
  <section>
    <h2>Ratios</h2>
    <table>
      <thead><tr><th></th><th>Mar 2023</th><th>Mar 2024</th><th>Mar 2025</th></tr></thead>
      <tbody>
        <tr><td>Net Interest Margin %</td><td>3.9</td><td>4.1</td><td>4.3</td></tr>
        <tr><td>Gross NPA %</td><td>1.30</td><td>1.20</td><td>1.10</td></tr>
        <tr><td>Net NPA %</td><td>0.40</td><td>0.35</td><td>0.30</td></tr>
        <tr><td>Capital Adequacy Ratio %</td><td>18.0</td><td>18.5</td><td>19.2</td></tr>
      </tbody>
    </table>
  </section>
</body></html>
"""


def test_extract_bank_ratios_from_screener_fixture():
    from bs4 import BeautifulSoup
    from stocks.data_ingestion.fetch_screener_fundamentals import _extract_bank_ratios

    soup = BeautifulSoup(_BANK_HTML, "html.parser")
    out = _extract_bank_ratios(soup)
    assert out["scrn_nim"] == 4.3            # latest column wins
    assert out["scrn_gross_npa"] == 1.10
    assert out["scrn_net_npa"] == 0.30
    assert out["scrn_car"] == 19.2
    assert out["scrn_casa"] == 38.4          # from top-ratios


def test_extract_bank_ratios_empty_for_non_bank():
    from bs4 import BeautifulSoup
    from stocks.data_ingestion.fetch_screener_fundamentals import _extract_bank_ratios

    html = '<html><body><ul id="top-ratios">' \
           '<li><span class="name">Stock P/E</span><span class="number">28.1</span></li>' \
           '</ul></body></html>'
    out = _extract_bank_ratios(BeautifulSoup(html, "html.parser"))
    assert out == {}                         # no bank labels → nothing surfaced


def _bank_df(**scrn):
    base = {
        "date": pd.Timestamp("2026-06-15"),
        "close": 1450.0,
        "sector": "Financials",
        "sub_sector": "Private Banks",
        "scrn_pe": 18.2,
        "scrn_roe": 16.2,
    }
    base.update(scrn)
    return pd.DataFrame([base])


def test_digest_bank_metrics_block_present_when_columns_exist():
    from services.digest.symbol_digest import _bank_metrics

    df = _bank_df(scrn_nim=4.3, scrn_gross_npa=1.10, scrn_net_npa=0.30, scrn_car=19.2, scrn_casa=38.4)
    bm = _bank_metrics(df)
    assert bm["nim"] == 4.3
    assert bm["gross_npa"] == 1.10
    assert bm["net_npa"] == 0.30
    assert bm["car"] == 19.2
    assert bm["casa"] == 38.4


def test_digest_bank_metrics_empty_for_non_bank():
    from services.digest.symbol_digest import _bank_metrics
    # No scrn_nim/npa/car columns at all → empty block (non-bank).
    assert _bank_metrics(_bank_df()) == {}


def test_comparison_surfaces_bank_metrics_and_drops_debt_equity():
    from services.signaling.comparison import assemble_comparison

    rows = [
        {"symbol": "HDFCBANK", "sector": "Financials", "as_of": "2026-06-15",
         "values": {"close": 1450.0, "change_1d": 0.5, "pe": 18.2, "roe": 16.2,
                    "net_margin": 25.0, "debt_equity": None,
                    "nim": 4.3, "gross_npa": 1.10, "net_npa": 0.30, "car": 19.2}},
        {"symbol": "ICICIBANK", "sector": "Financials", "as_of": "2026-06-15",
         "values": {"close": 1180.0, "change_1d": -0.2, "pe": 17.8, "roe": 17.5,
                    "net_margin": 27.0, "debt_equity": None,
                    "nim": 4.5, "gross_npa": 1.90, "net_npa": 0.45, "car": 16.5}},
    ]
    block = assemble_comparison(rows)
    keys = {m["key"] for m in block["metrics"]}
    assert {"nim", "gross_npa", "net_npa", "car"} <= keys
    assert "debt_equity" not in keys                 # both None → row dropped
    by = {m["key"]: m for m in block["metrics"]}
    assert by["nim"]["best"] == "ICICIBANK"          # higher NIM
    assert by["gross_npa"]["best"] == "HDFCBANK"     # lower NPA
    assert by["car"]["best"] == "HDFCBANK"           # higher capital adequacy
