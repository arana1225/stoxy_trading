"""Concall (earnings-call) transcript scraper — Part 2 Stage A.

Screener.in lists per-company concall transcript PDFs (in its Documents/Concalls
section). This module:
  - parse_concalls(html, symbol)  -> [{symbol, date, transcript_url}]   (pure, tested)
  - extract_pdf_text(pdf_bytes)   -> str                                (pypdf, graceful)
  - fetch_concalls(symbol, ...)   -> [DocInput-shaped dicts]            (network)
  - batch_fetch_concalls(symbols) -> {symbol: count}                    (network)

Output dicts are shaped for services.embedding.ingest.chunk_and_upsert with
doc_type='concall', so Stage B reuses the existing chunk + Gemini-embed + pgvector
upsert pipeline (no new infra). Everything degrades to empty on error — never raises.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

import requests
from bs4 import BeautifulSoup

from stocks.data_ingestion.http_util import polite_get

logger = logging.getLogger("stoxy.data_ingestion.fetch_concalls")

_COMPANY_URL = "https://www.screener.in/company/{symbol}/consolidated/"
_COMPANY_URL_STANDALONE = "https://www.screener.in/company/{symbol}/"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}
_REQUEST_DELAY_S = 1.5
_MONTH_YEAR_RE = re.compile(r"([A-Z][a-z]{2,8}\s+\d{4})")


def _concall_source_id(symbol: str, date_label: str) -> str:
    """Stable, symbol-scoped id for idempotent upserts."""
    norm_date = re.sub(r"\s+", "-", (date_label or "").strip().lower())
    return f"concall:{symbol.upper()}:{norm_date}"


def parse_concalls(html: str, symbol: str) -> list[dict]:
    """Extract transcript links + dates from a Screener company page.

    Robust to Screener markup churn: scoped to the concalls section when present,
    keyed off anchor text matching "Transcript" and a nearby month-year label.
    """
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception as exc:
        logger.warning("parse_concalls: soup failed for %s: %s", symbol, exc)
        return []

    section = soup.find(id="concalls") or soup.find(
        class_=re.compile(r"concall", re.I)
    )
    scope = section or soup
    if section is None:
        # No concalls section at all → nothing to parse (avoid matching stray links).
        return []

    out: list[dict] = []
    seen: set[str] = set()
    for a in scope.find_all("a"):
        if not re.search(r"transcript", a.get_text(" ", strip=True), re.I):
            continue
        href = (a.get("href") or "").strip()
        if not href:
            continue
        row = a.find_parent("li") or a.parent
        date_label = ""
        if row is not None:
            m = _MONTH_YEAR_RE.search(row.get_text(" ", strip=True))
            if m:
                date_label = m.group(1)
        key = _concall_source_id(symbol, date_label) + "|" + href
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "symbol": symbol.upper(),
            "date": date_label,
            "transcript_url": href,
        })
    return out


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extract text from a transcript PDF. Returns '' on any failure."""
    if not pdf_bytes:
        return ""
    try:
        import io
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(pdf_bytes))
        parts = []
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:
                continue
        return "\n".join(parts).strip()
    except Exception as exc:
        logger.debug("extract_pdf_text failed: %s", exc)
        return ""


def _iso_from_label(date_label: str) -> Optional[str]:
    """'May 2024' -> '2024-05-01' (first of month). None if unparseable."""
    from datetime import datetime
    for fmt in ("%b %Y", "%B %Y"):
        try:
            return datetime.strptime(date_label.strip(), fmt).date().replace(day=1).isoformat()
        except (ValueError, AttributeError):
            continue
    return None


def fetch_concalls(
    symbol: str,
    session: Optional[requests.Session] = None,
    max_transcripts: int = 4,
) -> list[dict]:
    """Fetch the most recent concall transcripts for one symbol.

    Returns DocInput-shaped dicts (doc_type='concall') ready for chunk_and_upsert.
    Bounded by max_transcripts (most recent first as Screener lists them).
    """
    sess = session or requests.Session()
    try:
        resp = polite_get(sess, _COMPANY_URL.format(symbol=symbol), headers=_HEADERS, timeout=15)
        if resp.status_code == 404:
            resp = polite_get(
                sess, _COMPANY_URL_STANDALONE.format(symbol=symbol), headers=_HEADERS, timeout=15
            )
        resp.raise_for_status()
    except Exception as exc:
        logger.warning("fetch_concalls: page fetch failed for %s: %s", symbol, exc)
        return []

    concalls = parse_concalls(resp.text, symbol)[:max_transcripts]
    out: list[dict] = []
    for c in concalls:
        url = c["transcript_url"]
        try:
            time.sleep(_REQUEST_DELAY_S)
            pdf_resp = polite_get(sess, url, headers=_HEADERS, timeout=30)
            pdf_resp.raise_for_status()
            text = extract_pdf_text(pdf_resp.content)
        except Exception as exc:
            logger.warning("fetch_concalls: transcript fetch failed (%s %s): %s",
                           symbol, c["date"], exc)
            continue
        if not text or len(text) < 200:  # skip empties / scanned-image PDFs
            logger.info("fetch_concalls: empty/too-short transcript %s %s", symbol, c["date"])
            continue
        out.append({
            "doc_id": None,
            "ticker": symbol.upper(),
            "doc_type": "concall",
            "source_id": _concall_source_id(symbol, c["date"]),
            "source_url": url,
            "published_at": _iso_from_label(c["date"]),
            "title": f"{symbol.upper()} Earnings Call Transcript — {c['date']}".strip(" —"),
            "text": text,
        })
    logger.info("fetch_concalls %s: %d transcripts with text", symbol, len(out))
    return out


def batch_fetch_concalls(symbols: list[str], max_transcripts: int = 4) -> dict[str, int]:
    """Fetch + embed concalls for several symbols. Returns {symbol: chunks_upserted}."""
    from services.embedding.ingest import chunk_and_upsert

    sess = requests.Session()
    summary: dict[str, int] = {}
    for sym in symbols:
        docs = fetch_concalls(sym, session=sess, max_transcripts=max_transcripts)
        summary[sym] = chunk_and_upsert(docs) if docs else 0
        time.sleep(_REQUEST_DELAY_S)
    return summary
