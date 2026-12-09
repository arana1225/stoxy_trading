#!/usr/bin/env python3
"""
Auto-classify new NSE stocks into sectors and append them to sector_map.yaml.

Run after adding symbols to cfg["underlyings"] in stocks_config.yaml.
Idempotent: already-mapped symbols are silently skipped.

Classification pipeline (per symbol):
  1. yfinance Ticker("{symbol}.NS").info → mapped to NIFTY sector taxonomy
  2. Claude LLM (services.llm.claude_provider) when yfinance data is absent/ambiguous
  3. sector: Unknown  — written anyway, flagged with a TODO comment

New entries are appended at the end of the `mapping:` block in sector_map.yaml.
Existing entries and all comments/formatting are left untouched.

Usage:
  python -m scripts.auto_classify_sectors                  # check all underlyings
  python -m scripts.auto_classify_sectors --symbols DMART,NAUKRI,PAYTM
  python -m scripts.auto_classify_sectors --dry-run        # print what would be written
"""

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("stoxy.auto_classify_sectors")


# ---------------------------------------------------------------------------
# Sector taxonomy constants
# ---------------------------------------------------------------------------

NIFTY_SECTORS = [
    "Technology",
    "Financials",
    "Healthcare",
    "Consumer Staples",
    "Consumer Discretionary",
    "Materials",
    "Energy",
    "Industrials",
    "Utilities",
    "Communication",
    "Realty",
]

# yfinance sector label → NIFTY sector
_YF_SECTOR_MAP: Dict[str, str] = {
    "Technology": "Technology",
    "Financial Services": "Financials",
    "Healthcare": "Healthcare",
    "Consumer Defensive": "Consumer Staples",
    "Consumer Cyclical": "Consumer Discretionary",
    "Basic Materials": "Materials",
    "Energy": "Energy",
    "Industrials": "Industrials",
    "Utilities": "Utilities",
    "Communication Services": "Communication",
    "Real Estate": "Realty",
}

# yfinance industry label → sub_sector (best-effort; LLM used when missing)
_YF_INDUSTRY_TO_SUBSECTOR: Dict[str, str] = {
    # Technology
    "Software—Infrastructure": "IT Services",
    "Software—Application": "IT Services",
    "Information Technology Services": "IT Services",
    # Financials
    "Banks—Regional": "Private Bank",
    "Banks—Diversified": "Private Bank",
    "Asset Management": "Asset Management",
    "Insurance—Life": "Insurance",
    "Insurance—Diversified": "Insurance",
    "Credit Services": "NBFC",
    "Capital Markets": "NBFC",
    "Financial Data & Stock Exchanges": "NBFC",
    # Healthcare
    "Drug Manufacturers—General": "Pharma",
    "Drug Manufacturers—Specialty & Generic": "Pharma",
    "Biotechnology": "Pharma",
    "Hospitals": "Hospitals",
    "Medical Devices": "Healthcare Equipment",
    "Diagnostics & Research": "Diagnostics",
    # Consumer
    "Auto Manufacturers": "Auto",
    "Auto Parts": "Auto Parts",
    "Restaurants": "QSR",
    "Internet Retail": "E-Commerce",
    "Specialty Retail": "Retail",
    "Household & Personal Products": "FMCG Personal Care",
    "Packaged Foods": "FMCG Foods",
    "Beverages—Non-Alcoholic": "FMCG Foods",
    "Tobacco": "Tobacco Diversified",
    "Luxury Goods": "Jewellery",
    "Apparel Retail": "Retail",
    "Discount Stores": "Retail",
    "Food Retail": "Grocery Retail",
    "Department Stores": "Retail",
    "Internet Content & Information": "Tech Platform",
    "Internet Retail": "E-Commerce",
    "Specialty Chemicals": "Specialty Chemicals",
    # Materials
    "Steel": "Steel",
    "Aluminum": "Metals",
    "Other Industrial Metals & Mining": "Metals",
    "Coal": "Coal",
    "Building Materials": "Cement",
    "Chemicals": "Specialty Chemicals",
    # Energy
    "Oil & Gas Integrated": "Oil and Gas",
    "Oil & Gas Refining & Marketing": "Oil and Gas",
    "Oil & Gas E&P": "Oil and Gas",
    # Industrials
    "Engineering & Construction": "Engineering Construction",
    "Infrastructure Operations": "Ports Logistics",
    "Aerospace & Defense": "Defense Aerospace",
    "Conglomerates": "Conglomerate",
    # Utilities / Communication
    "Utilities—Regulated Electric": "Power",
    "Utilities—Independent Power Producers": "Power",
    "Telecom Services": "Telecom",
    "Entertainment": "Media",
    "Broadcasting": "Media",
}


# ---------------------------------------------------------------------------
# Classification via yfinance
# ---------------------------------------------------------------------------

def _classify_via_yfinance(symbol: str) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """
    Return (sector, sub_sector, company_name, market_cap_tier) from yfinance, or (None, None, None, None).
    Tries {symbol}.NS suffix for NSE stocks.

    market_cap_tier buckets (approximate INR thresholds at ₹83/USD):
      large  — > ₹20,000 Cr  (NIFTY100 universe)
      mid    — ₹5,000–20,000 Cr  (NIFTY150 universe)
      small  — < ₹5,000 Cr
    """
    try:
        import yfinance as yf
    except ImportError:
        return None, None, None, None

    ticker_str = f"{symbol}.NS"
    try:
        info = yf.Ticker(ticker_str).info
    except Exception as exc:
        logger.debug("yfinance info failed for %s: %s", ticker_str, exc)
        return None, None, None, None

    yf_sector = info.get("sector", "") or ""
    yf_industry = info.get("industry", "") or ""
    company_name = info.get("longName") or info.get("shortName") or symbol

    sector = _YF_SECTOR_MAP.get(yf_sector)
    sub_sector = _YF_INDUSTRY_TO_SUBSECTOR.get(yf_industry)

    # Market-cap tier. yfinance marketCap for ".NS" listings is in INR, so the
    # thresholds must be INR too (the old USD thresholds bucketed nearly every NSE
    # stock as "large"): large > ₹20,000 Cr, mid ₹5,000–20,000 Cr, else small.
    mc = info.get("marketCap") or 0
    if mc >= 200_000_000_000:        # ₹20,000 Cr
        market_cap_tier = "large"
    elif mc >= 50_000_000_000:       # ₹5,000 Cr
        market_cap_tier = "mid"
    elif mc > 0:
        market_cap_tier = "small"
    else:
        market_cap_tier = None

    logger.debug(
        "%s: yf_sector=%r yf_industry=%r → sector=%s sub_sector=%s market_cap_tier=%s",
        symbol, yf_sector, yf_industry, sector, sub_sector, market_cap_tier,
    )
    return sector, sub_sector, company_name, market_cap_tier


# ---------------------------------------------------------------------------
# Classification via Claude LLM
# ---------------------------------------------------------------------------

_LLM_SYSTEM = (
    "You are a financial analyst specialising in NSE-listed Indian equities. "
    "Your task is to classify a stock into the NIFTY sector taxonomy."
)

_LLM_PROMPT_TEMPLATE = """\
Classify the NSE-listed Indian stock below into the NIFTY sector taxonomy.

Available sectors (pick exactly one):
{sectors}

Stock: {symbol}{company_hint}

Respond with ONLY a valid JSON object — no markdown, no explanation:
{{"sector": "<sector from the list above>", "sub_sector": "<specific business model label>"}}

sub_sector examples by sector:
- Technology: IT Services, Tech Hardware
- Financials: Private Bank, PSU Bank, NBFC, Insurance, Asset Management, Fintech
- Healthcare: Pharma, Hospitals, Diagnostics, Healthcare Equipment
- Consumer Staples: FMCG Foods, FMCG Personal Care, Tobacco Diversified
- Consumer Discretionary: Auto, Auto Parts, Paints, Jewellery, QSR, Retail, E-Commerce
- Materials: Steel, Metals, Cement, Specialty Chemicals
- Energy: Oil and Gas, Coal, Renewable Energy, Conglomerate
- Industrials: Engineering Construction, Ports Logistics, Defense Aerospace
- Utilities: Power
- Communication: Telecom, Media
- Realty: Real Estate
"""


def _classify_via_llm(symbol: str, company_name: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    """Return (sector, sub_sector) from Claude, or (None, None) on failure."""
    try:
        from services.llm.claude_provider import complete
    except ImportError:
        return None, None

    company_hint = f" ({company_name})" if company_name else ""
    prompt = _LLM_PROMPT_TEMPLATE.format(
        sectors="\n".join(f"- {s}" for s in NIFTY_SECTORS),
        symbol=symbol,
        company_hint=company_hint,
    )

    try:
        response = complete(prompt, system_suffix=_LLM_SYSTEM, max_tokens=100)
        if not response:
            return None, None
        # Extract the first JSON object from the response
        start = response.find("{")
        end = response.rfind("}") + 1
        if start == -1 or end == 0:
            return None, None
        obj = json.loads(response[start:end])
        sector = obj.get("sector")
        sub_sector = obj.get("sub_sector")
        if sector not in NIFTY_SECTORS:
            logger.warning("LLM returned invalid sector %r for %s", sector, symbol)
            return None, None
        return sector, sub_sector or sector
    except Exception as exc:
        logger.debug("LLM classification failed for %s: %s", symbol, exc)
        return None, None


# ---------------------------------------------------------------------------
# YAML append
# ---------------------------------------------------------------------------

def _sector_map_path() -> Path:
    here = Path(__file__).resolve().parent.parent
    return here / "stocks" / "config" / "sector_map.yaml"


def _load_existing_mapping_keys() -> set:
    """Return the set of symbols already in sector_map.yaml mapping."""
    import yaml
    path = _sector_map_path()
    if not path.is_file():
        return set()
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return set(data.get("mapping", {}).keys())


def _append_entries(entries: List[Dict]) -> None:
    """
    Append new classification entries to sector_map.yaml in-place.
    Existing content is preserved byte-for-byte; new entries are appended
    at the end of the file under an auto-classification comment block.
    """
    if not entries:
        return

    path = _sector_map_path()
    today = __import__("datetime").date.today().isoformat()

    lines = [f"\n  # Auto-classified {today} by scripts/auto_classify_sectors.py\n"]
    for entry in entries:
        symbol = entry["symbol"]
        sector = entry["sector"]
        sub_sector = entry.get("sub_sector") or sector
        market_cap_tier = entry.get("market_cap_tier")
        flag = "  # TODO: verify sector assignment" if sector == "Unknown" else ""
        # Quote symbols that contain special characters
        needs_quote = any(c in symbol for c in "&-/.")
        sym_key = f'"{symbol}"' if needs_quote else symbol
        mc_field = f', market_cap_tier: "{market_cap_tier}"' if market_cap_tier else ""
        lines.append(f"  {sym_key}: {{ sector: {sector}, sub_sector: \"{sub_sector}\"{mc_field} }}{flag}\n")

    with open(path, "a", encoding="utf-8") as fh:
        fh.writelines(lines)

    logger.info("Appended %d entries to %s", len(entries), path)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def auto_classify_sectors(
    symbols: Optional[List[str]] = None,
    dry_run: bool = False,
    rate_limit_s: float = 1.0,
) -> Dict:
    """
    Detect unmapped symbols and classify them into sector_map.yaml.

    Parameters
    ----------
    symbols   : list of symbols to process; defaults to cfg["underlyings"]
    dry_run   : if True, print what would be written but don't modify the file
    rate_limit_s: seconds to wait between yfinance calls (avoid rate limiting)

    Returns
    -------
    dict with keys: classified, skipped_existing, failed, entries
    """
    from core.config import load_stocks_config

    cfg = load_stocks_config()
    if symbols is None:
        symbols = list(cfg.get("underlyings", []))

    existing_keys = _load_existing_mapping_keys()
    new_symbols = [s for s in symbols if s not in existing_keys]

    if not new_symbols:
        logger.info("All %d symbols already mapped in sector_map.yaml — nothing to do", len(symbols))
        return {"classified": 0, "skipped_existing": len(symbols), "failed": 0, "entries": []}

    logger.info(
        "%d symbols need classification: %s",
        len(new_symbols), ", ".join(new_symbols),
    )

    entries = []
    failed = []

    for symbol in new_symbols:
        logger.info("Classifying %s ...", symbol)

        # Step 1 — yfinance
        sector, sub_sector, company_name, market_cap_tier = _classify_via_yfinance(symbol)
        source = "yfinance"

        # Step 2 — LLM fallback (sector/sub_sector only; LLM can't determine market cap)
        if sector is None:
            logger.info("  yfinance gave no sector for %s — trying LLM", symbol)
            sector, sub_sector = _classify_via_llm(symbol, company_name)
            source = "llm"

        # Step 3 — Unknown fallback
        if sector is None:
            logger.warning("  Both classifiers failed for %s — marking Unknown", symbol)
            sector, sub_sector = "Unknown", "Unknown"
            source = "fallback"

        entry = {
            "symbol": symbol,
            "sector": sector,
            "sub_sector": sub_sector or sector,
            "company_name": company_name,
            "market_cap_tier": market_cap_tier,
            "source": source,
        }
        entries.append(entry)
        logger.info(
            "  %s → sector=%s sub_sector=%s market_cap_tier=%s [via %s]",
            symbol, sector, sub_sector, market_cap_tier, source,
        )
        time.sleep(rate_limit_s)

    if dry_run:
        logger.info("[DRY RUN] Would append %d entries:", len(entries))
        for e in entries:
            print(f"  {e['symbol']}: sector={e['sector']} sub_sector={e['sub_sector']} [{e['source']}]")
        return {
            "classified": len(entries),
            "skipped_existing": len(existing_keys),
            "failed": 0,
            "entries": entries,
        }

    _append_entries(entries)

    # Invalidate the cached taxonomy so callers see the new entries immediately
    try:
        from core.sector_taxonomy import reload_taxonomy
        reload_taxonomy()
    except Exception:
        pass

    logger.info(
        "Done — classified=%d  skipped_existing=%d  failed=%d",
        len(entries), len(existing_keys), len(failed),
    )
    return {
        "classified": len(entries),
        "skipped_existing": len(existing_keys),
        "failed": len(failed),
        "entries": entries,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Auto-classify new NSE stocks into sector_map.yaml")
    parser.add_argument("--symbols", type=str, default=None, help="Comma-separated symbols (default: cfg.underlyings)")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be written without modifying the file")
    args = parser.parse_args()

    syms = [s.strip() for s in args.symbols.split(",")] if args.symbols else None
    result = auto_classify_sectors(symbols=syms, dry_run=args.dry_run)
    print(json.dumps(result, indent=2))
