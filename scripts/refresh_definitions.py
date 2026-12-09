"""
Volatile definitions refresh pipeline.

Checks tax rates, SEBI thresholds, and market-structure rules against live
authoritative sources (incometaxindia.gov.in, nseindia.com, sebi.gov.in).
Falls back to Claude API cross-check when source pages are unreachable.

Mode 1 — check only (default):
    python -m scripts.refresh_definitions
    Prints discrepancies. Writes config/definitions_review.json.
    Does NOT touch the DB.

Mode 2 — apply confirmed changes:
    python -m scripts.refresh_definitions --apply
    Upserts only entries where source_confirmed=True.
    Entries flagged NEEDS_REVIEW are never auto-applied; fix them manually.

Schedule: Mondays via daily_ingestion_pipeline.step_definitions_check().
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger("stoxy.refresh_definitions")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

_DEFAULT_DB = Path(__file__).parent.parent / "storage" / "stoxy.db"
_REVIEW_FILE = Path(__file__).parent.parent / "config" / "definitions_review.json"
_HTTP_TIMEOUT = 12

# ---------------------------------------------------------------------------
# Volatile definition registry
#
# Each entry defines:
#   slug            — DB slug to check/update
#   term            — human-readable term name
#   category        — "tax_rate" | "sebi_regulation" | "market_structure"
#   body            — the DB body we believe is correct right now
#   confirm_keywords — ALL of these must appear in a source page to confirm
#   source_urls     — ordered list of authoritative URLs to check (primary first)
#   verify_query    — question sent to Claude as fallback
#
# "stable" definitions (P/E, EBITDA, Beta, etc.) are not listed here; they
# never change and do not need a refresh cycle.
# ---------------------------------------------------------------------------
_VOLATILE: list[dict] = [
    {
        "slug": "ltcg",
        "term": "LTCG (Long-Term Capital Gains)",
        "category": "tax_rate",
        "body": (
            "LTCG on listed equity is taxed at 12.5% (Budget 2024, effective July 2024) "
            "for gains above ₹1.25L per year. Holding period > 12 months qualifies as "
            "long-term for equity. Grandfathering: gains accrued before Jan 31, 2018 are "
            "exempt. STT must have been paid on purchase and sale. Debt MF LTCG = slab "
            "rate (no indexation post March 2023 budget change)."
        ),
        "confirm_keywords": ["1.25", "12.5"],
        "source_urls": [
            "https://incometaxindia.gov.in/charts%20%26%20tables/tax-rates.htm",
            "https://cleartax.in/s/ltcg-tax",
        ],
        "verify_query": (
            "What is the current LTCG tax rate (%) and exemption limit (₹) for listed equity "
            "in India for FY 2026-27 (AY 2027-28)? Reply in one sentence with the exact numbers."
        ),
    },
    {
        "slug": "stcg",
        "term": "STCG (Short-Term Capital Gains)",
        "category": "tax_rate",
        "body": (
            "STCG on listed equity is taxed at 20% (Budget 2024, effective July 2024). "
            "Holding period ≤ 12 months. STT must be paid. STCG from debt funds taxed at "
            "slab rate. Intraday equity is treated as speculative business income — taxed "
            "at slab rate, losses can only offset speculative gains."
        ),
        "confirm_keywords": ["20"],
        "source_urls": [
            "https://incometaxindia.gov.in/charts%20%26%20tables/tax-rates.htm",
            "https://cleartax.in/s/short-term-capital-gains-tax",
        ],
        "verify_query": (
            "What is the current STCG tax rate for listed equity in India for FY 2026-27? "
            "Reply in one sentence with the exact rate (%)."
        ),
    },
    {
        "slug": "stt",
        "term": "STT (Securities Transaction Tax)",
        "category": "tax_rate",
        "body": (
            "STT is levied on every equity trade on Indian exchanges. "
            "Delivery purchase: 0.1%. Delivery sale: 0.1%. "
            "Intraday (non-delivery): 0.025% (sell side only). "
            "F&O options sell: 0.0625% on premium. "
            "STT is auto-deducted by the broker and is non-refundable. "
            "It is not deductible as a business expense if you are a non-trader investor."
        ),
        "confirm_keywords": ["0.1", "0.025"],
        "source_urls": [
            "https://www.nseindia.com/trade/transaction-cost",
            "https://cleartax.in/s/securities-transaction-tax",
        ],
        "verify_query": (
            "What are the current STT rates in India for delivery equity, intraday, and F&O options? "
            "Reply with the exact percentages for each category."
        ),
    },
    {
        "slug": "circuit-breaker",
        "term": "Circuit Breaker (Upper / Lower Circuit)",
        "category": "sebi_regulation",
        "body": (
            "A circuit breaker halts trading when a stock or index moves beyond a preset % "
            "in a session. For individual stocks: ±5%, ±10%, or ±20% depending on market "
            "cap/liquidity. For indices: NIFTY triggers at 10%, 15%, 20% moves. "
            "Upper circuit = stock locked at the high (no sellers, only buyers). "
            "Lower circuit = stock locked at the low (no buyers, only sellers)."
        ),
        "confirm_keywords": ["10", "15", "20"],
        "source_urls": [
            "https://www.nseindia.com/trade/circuit-filters",
            "https://www.sebi.gov.in/legal/circulars/",
        ],
        "verify_query": (
            "What are the current SEBI/NSE circuit breaker thresholds for NIFTY index in India? "
            "Are they still 10%, 15%, 20%? Reply with the exact current values."
        ),
    },
    {
        "slug": "t1-settlement",
        "term": "T+1 Settlement",
        "category": "market_structure",
        "body": (
            "India moved to T+1 settlement for equity by January 2023 (phased rollout). "
            "This means shares bought today are credited to your Demat and funds are released "
            "to the seller the very next trading day. Previously T+2. "
            "T+1 reduces counterparty risk and reduces the time your money is locked in "
            "transit. SEBI introduced optional T+0 settlement (beta) for select stocks from "
            "March 2024 — this is separate from the mandatory T+1 cycle for all equities."
        ),
        "confirm_keywords": ["T+1"],
        "source_urls": [
            "https://www.sebi.gov.in/legal/circulars/",
            "https://www.nseindia.com/",
        ],
        "verify_query": (
            "Is mandatory equity settlement in India currently T+1 or T+0 as of 2026? "
            "Has SEBI moved to mandatory T+0? Reply with the current settlement cycle."
        ),
    },
    {
        "slug": "buyback-tax",
        "term": "Buyback Taxation (Share Buyback Tax)",
        "category": "tax_rate",
        "body": (
            "Since 1 October 2024 (Finance Act 2024), a share buyback is taxed in the "
            "SHAREHOLDER's hands, NOT the company. The entire buyback consideration "
            "received is treated as a DEEMED DIVIDEND — taxed as 'Income from Other "
            "Sources' at the shareholder's income-tax slab rate, with 10% TDS "
            "(Section 194) for residents above the threshold. The earlier company-level "
            "buyback tax under Section 115QA — under which buybacks were tax-free in the "
            "shareholder's hands — has been ABOLISHED. Separately, the cost of "
            "acquisition of the tendered shares becomes a CAPITAL LOSS (the capital-gains "
            "sale value is deemed nil), which can be set off against other capital gains "
            "and carried forward up to 8 years. Do NOT say a buyback is taxed only at the "
            "company level or is tax-free for shareholders — that is the pre-Oct-2024 "
            "rule. Consult a CA; Budget specifics can change."
        ),
        "confirm_keywords": ["buyback", "dividend"],
        "source_urls": [
            "https://cleartax.in/s/buyback-of-shares",
            "https://incometaxindia.gov.in/",
        ],
        "verify_query": (
            "For FY 2026-27, how is a listed-company share buyback taxed in India — at the "
            "company level under Section 115QA, or as deemed dividend income in the "
            "shareholder's hands? State who is taxed and the TDS rate."
        ),
    },
    {
        "slug": "tax-loss-harvesting",
        "term": "Tax-Loss Harvesting / Wash Sale (India)",
        "category": "tax_rate",
        "body": (
            "Tax-loss harvesting means selling a holding at a loss to book a capital loss "
            "that offsets capital gains and lowers your tax. In INDIA there is NO "
            "WASH-SALE RULE for shares or equity mutual funds — you can sell at a loss and "
            "BUY BACK THE SAME stock (even the same day) and still claim the capital loss. "
            "This is legitimate and common. The 30-day wash-sale rule that disallows the "
            "loss on a quick rebuy is a UNITED STATES rule and does NOT apply in India. "
            "Short-term losses offset STCG or LTCG; long-term losses offset only LTCG; "
            "unused losses carry forward up to 8 assessment years if the return is filed on "
            "time. The only genuine caveat: the sale must be a real, bona-fide market "
            "transaction — normal harvest-and-rebuy is fine; only artificial same-price "
            "circular trades created purely to manufacture a loss could be questioned. Do "
            "NOT warn a user off a legitimate rebuy by invoking a 'wash-sale' rule."
        ),
        "confirm_keywords": ["harvesting"],
        "source_urls": [
            "https://cleartax.in/s/tax-loss-harvesting",
            "https://incometaxindia.gov.in/",
        ],
        "verify_query": (
            "Does India have a wash-sale rule for equities in FY 2026-27 — can an investor "
            "sell shares at a loss and rebuy the same shares immediately and still claim the "
            "capital loss? Reply yes/no and state the rule."
        ),
    },
    {
        "slug": "dividend",
        "term": "Dividend (Interim / Final)",
        "category": "tax_rate",
        "body": (
            "A dividend is the company's cash distribution to shareholders from profits. "
            "Interim dividend: paid during the financial year. Final dividend: approved at AGM. "
            "Record date: must own shares on this date to receive dividend. "
            "Ex-dividend date: first day shares trade without dividend entitlement "
            "(typically 1 trading day before record date). "
            "Tax: dividends are taxed as income at slab rate (DDT abolished April 2020). "
            "TDS at 10% if annual dividend from a company exceeds ₹5,000."
        ),
        "confirm_keywords": ["5,000", "10%", "slab"],
        "source_urls": [
            "https://incometaxindia.gov.in/",
            "https://cleartax.in/s/dividend-tax-india",
        ],
        "verify_query": (
            "What is the current TDS threshold and rate on equity dividends in India for FY 2026-27? "
            "Is the ₹5,000 threshold and 10% TDS still in effect? Reply with exact figures."
        ),
    },
]


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; StoxyBot/1.0; +https://stoxy.in)",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-IN,en;q=0.9",
}


def _fetch_url(url: str) -> Optional[str]:
    """Fetch a URL and return the page text. Returns None on failure."""
    try:
        req = urllib.request.Request(url, headers=_HEADERS)
        with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
            raw = resp.read()
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                return raw.decode("latin-1")
    except Exception as exc:
        logger.debug("fetch_url(%s) failed: %s", url, exc)
        return None


def _check_url(url: str, keywords: list[str]) -> tuple[bool, list[str]]:
    """
    Fetch a URL and check whether ALL keywords appear in the page content.
    Returns (all_found, list_of_found_keywords).
    """
    content = _fetch_url(url)
    if content is None:
        return False, []
    found = [kw for kw in keywords if kw in content]
    return len(found) == len(keywords), found


# ---------------------------------------------------------------------------
# Claude fallback
# ---------------------------------------------------------------------------

def _verify_via_llm(query: str, current_body: str) -> tuple[Optional[bool], str]:
    """
    Ask the configured LLM (Gemini or Claude, per LLM_PROVIDER) whether the
    current body text still looks correct.

    Returns (confirmed: bool|None, note: str).
    None means LLM was unavailable or gave an unclear answer.
    """
    try:
        from services.llm.claude_provider import complete, _get_client
        if _get_client() is None:
            return None, "No LLM provider configured (set GEMINI_API_KEY or ANTHROPIC_API_KEY)"

        prompt = (
            f"CURRENT STOXY DEFINITION:\n{current_body}\n\n"
            f"VERIFICATION QUESTION: {query}\n\n"
            "Does the current definition above accurately reflect the current (FY 2026-27) "
            "Indian regulatory/tax position? If yes, reply: CONFIRMED. "
            "If you know of any change, reply: CHANGED — then state the exact new figure. "
            "If you are uncertain, reply: UNCERTAIN."
        )
        response = complete(prompt, max_tokens=200)
        if not response:
            return None, "Claude returned empty response"

        resp_upper = response.upper()
        if "CONFIRMED" in resp_upper:
            return True, f"LLM: {response.strip()[:160]}"
        if "CHANGED" in resp_upper:
            return False, f"LLM flagged change: {response.strip()[:300]}"
        return None, f"LLM uncertain: {response.strip()[:160]}"
    except Exception as exc:
        logger.debug("LLM verify failed: %s", exc)
        return None, f"LLM unavailable: {exc}"


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _get_db_body(db_path: Path, slug: str) -> Optional[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(
            "SELECT body FROM definitions WHERE slug = ?", (slug,)
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _upsert_definition(db_path: Path, slug: str, term: str, body: str) -> None:
    """Delete-then-insert for FTS5 (no ON CONFLICT support)."""
    now = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("DELETE FROM definitions WHERE slug = ?", (slug,))
        conn.execute(
            "INSERT INTO definitions (id, slug, source_id, source_url, term, body, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), slug, "stoxy_definitions", "", term, body, now),
        )
        conn.commit()
        logger.info("Upserted definition: %s", slug)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Main check logic
# ---------------------------------------------------------------------------

def _check_one(entry: dict, db_path: Path) -> dict:
    """Run one volatile definition through URL check + Claude fallback."""
    slug = entry["slug"]
    current_db_body = _get_db_body(db_path, slug)

    result = {
        "slug": slug,
        "term": entry["term"],
        "category": entry["category"],
        "db_body": current_db_body,
        "expected_body": entry["body"],
        "source_confirmed": False,
        "source_method": None,
        "source_url_checked": None,
        "keywords_found": [],
        "needs_update": current_db_body != entry["body"],
        "notes": "",
    }

    # 1 — try source URLs
    for url in entry["source_urls"]:
        confirmed, found_kws = _check_url(url, entry["confirm_keywords"])
        result["source_url_checked"] = url
        result["keywords_found"] = found_kws
        if confirmed:
            result["source_confirmed"] = True
            result["source_method"] = "url"
            result["notes"] = (
                f"URL confirmed: all keywords {entry['confirm_keywords']} "
                f"found at {url}"
            )
            logger.info("[%s] ✓ URL confirmed at %s", slug, url)
            return result
        if found_kws:
            # Partial match — some but not all keywords found
            result["notes"] = (
                f"Partial match at {url}: found {found_kws} but missing "
                f"{[k for k in entry['confirm_keywords'] if k not in found_kws]}"
            )
            logger.info("[%s] ⚠ Partial match at %s", slug, url)
            break  # No point trying secondary with same partial result
        logger.debug("[%s] URL unreachable or keywords absent: %s", slug, url)

    # 2 — LLM fallback (Gemini or Claude, per LLM_PROVIDER)
    llm_confirmed, llm_note = _verify_via_llm(
        entry["verify_query"], entry["body"]
    )
    result["source_method"] = "llm"
    result["notes"] = llm_note

    if llm_confirmed is True:
        result["source_confirmed"] = True
        logger.info("[%s] ✓ LLM confirmed", slug)
    elif llm_confirmed is False:
        result["source_confirmed"] = False
        logger.warning("[%s] ⚠ LLM flagged a change: %s", slug, llm_note)
    else:
        logger.info("[%s] ○ Could not confirm via URL or LLM — needs manual review", slug)

    return result


def refresh_definitions(
    apply: bool = False,
    db_path: Optional[Path] = None,
) -> dict:
    """
    Check all volatile definitions against live sources.

    apply=True: upsert entries where source_confirmed=True and needs_update=True.
    Returns a summary dict.
    """
    db = db_path or _DEFAULT_DB
    run_at = datetime.now(timezone.utc).isoformat()
    checks = [_check_one(entry, db) for entry in _VOLATILE]

    confirmed = sum(1 for c in checks if c["source_confirmed"])
    needs_review = sum(1 for c in checks if not c["source_confirmed"])
    updated = 0

    if apply:
        for check, entry in zip(checks, _VOLATILE):
            if check["source_confirmed"] and check["needs_update"]:
                _upsert_definition(db, entry["slug"], entry["term"], entry["body"])
                updated += 1
        logger.info("Applied %d definition update(s)", updated)
    else:
        stale = [c for c in checks if c["needs_update"]]
        if stale:
            logger.warning(
                "DB has %d stale definition(s): %s. Run with --apply to update.",
                len(stale),
                [c["slug"] for c in stale],
            )

    review = {
        "run_at": run_at,
        "apply_mode": apply,
        "summary": {
            "total": len(checks),
            "confirmed": confirmed,
            "needs_review": needs_review,
            "updated": updated,
        },
        "checks": checks,
    }
    _REVIEW_FILE.parent.mkdir(parents=True, exist_ok=True)
    _REVIEW_FILE.write_text(json.dumps(review, indent=2, ensure_ascii=False))
    logger.info("Review written to %s", _REVIEW_FILE)
    return review


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh volatile Stoxy definitions")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply source-confirmed updates to the DB (default: check only)",
    )
    parser.add_argument("--db", default=None, help="Override DB path")
    args = parser.parse_args()

    result = refresh_definitions(
        apply=args.apply,
        db_path=Path(args.db) if args.db else None,
    )
    summary = result["summary"]
    logger.info(
        "Done. confirmed=%d needs_review=%d updated=%d",
        summary["confirmed"], summary["needs_review"], summary["updated"],
    )

    flagged = [c for c in result["checks"] if not c["source_confirmed"]]
    if flagged:
        logger.warning("Manual review needed for: %s", [c["slug"] for c in flagged])
        logger.warning("Edit scripts/seed_definitions.py → run with --apply after verification")
        return 1
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
