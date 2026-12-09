"""Part 2 Stage A — concall transcript scraper (offline-testable parts).

Locks the Screener concall-list parser (robust to class churn — keys off the
"Transcript" link text + a month-year label) and the PDF text-extraction wrapper's
graceful degradation. Live scraping/PDF download is exercised separately.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]

_SCREENER_HTML = """
<html><body>
  <section id="concalls" class="documents concalls">
    <h2>Concalls</h2>
    <ul class="list-links">
      <li class="flex">
        <div class="ink-600 font-weight-500">May 2024</div>
        <a href="https://www.bseindia.com/x/transcript_may2024.pdf" class="concall-link">Transcript</a>
        <a href="https://www.bseindia.com/x/ppt_may2024.pdf">PPT</a>
      </li>
      <li class="flex">
        <div class="ink-600 font-weight-500">Feb 2024</div>
        <a href="https://example.com/transcript_feb2024.pdf">Transcript</a>
      </li>
    </ul>
  </section>
  <a href="https://unrelated.com/annual_report.pdf">Annual Report</a>
</body></html>
"""


def test_parse_concalls_extracts_transcript_links_and_dates():
    from stocks.data_ingestion.fetch_concalls import parse_concalls
    out = parse_concalls(_SCREENER_HTML, "TCS")
    assert len(out) == 2
    by_date = {c["date"]: c for c in out}
    assert "May 2024" in by_date and "Feb 2024" in by_date
    assert by_date["May 2024"]["transcript_url"].endswith("transcript_may2024.pdf")
    assert all(c["symbol"] == "TCS" for c in out)


def test_parse_concalls_ignores_non_transcript_links():
    from stocks.data_ingestion.fetch_concalls import parse_concalls
    out = parse_concalls(_SCREENER_HTML, "TCS")
    urls = {c["transcript_url"] for c in out}
    assert not any("annual_report" in u for u in urls)   # outside concalls + not "Transcript"
    assert not any("ppt_" in u for u in urls)            # PPT link excluded


def test_parse_concalls_empty_when_no_section():
    from stocks.data_ingestion.fetch_concalls import parse_concalls
    assert parse_concalls("<html><body>no concalls here</body></html>", "TCS") == []


def test_extract_pdf_text_degrades_on_bad_bytes():
    from stocks.data_ingestion.fetch_concalls import extract_pdf_text
    assert extract_pdf_text(b"not a real pdf") == ""
    assert extract_pdf_text(b"") == ""


def test_source_id_is_stable_and_symbol_scoped():
    from stocks.data_ingestion.fetch_concalls import _concall_source_id
    a = _concall_source_id("TCS", "May 2024")
    b = _concall_source_id("tcs", "May 2024")
    assert a == b                       # case-insensitive, stable
    assert a != _concall_source_id("INFY", "May 2024")
