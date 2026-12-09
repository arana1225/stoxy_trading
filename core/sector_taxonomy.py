"""
Sector taxonomy loader.

Single source of truth for {symbol -> sector -> sub_sector} and NIFTY
sectoral index references. Loaded once per process from
`stocks/config/sector_map.yaml` and cached.

Used by:
  - services/risk/portfolio_decomposer (SECTOR_MAP back-compat)
  - services/strategies/sector_rotation (sector index lookup)
  - stocks/data_ingestion/fetch_sector_indices (index ingestion)
  - stocks/features/build_sector_features (sector-relative features)
  - api/routers/sectors (sector endpoints)
  - services/digest/symbol_digest (sector context block)
"""

import os
from functools import lru_cache
from typing import Dict, List, Optional

import yaml


def _taxonomy_path() -> str:
    """Resolve stocks/config/sector_map.yaml from project root."""
    here = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.abspath(os.path.join(here, os.pardir))
    return os.path.join(project_root, "stocks", "config", "sector_map.yaml")


@lru_cache(maxsize=1)
def load_sector_taxonomy() -> dict:
    """Load and cache the full sector taxonomy YAML."""
    path = _taxonomy_path()
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"Sector taxonomy not found at {path}. "
            "Expected stocks/config/sector_map.yaml relative to project root."
        )
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    for required in ("mapping", "sector_indices"):
        if required not in data:
            raise ValueError(
                f"sector_map.yaml at {path} is missing required key '{required}'."
            )
    return data


def get_sector(symbol: str) -> Optional[str]:
    """Return the top-level sector for a symbol, or None if unmapped."""
    entry = load_sector_taxonomy()["mapping"].get(symbol)
    return entry.get("sector") if entry else None


def get_sub_sector(symbol: str) -> Optional[str]:
    """
    Return the sub_sector for a symbol. Falls back to sector when
    sub_sector is absent (so callers always get a non-None label
    for mapped symbols).
    """
    entry = load_sector_taxonomy()["mapping"].get(symbol)
    if not entry:
        return None
    return entry.get("sub_sector") or entry.get("sector")


def get_sector_index_symbol(sector: str) -> Optional[str]:
    """Return the yfinance ticker for the sector's NIFTY index."""
    indices = load_sector_taxonomy().get("sector_indices", {})
    entry = indices.get(sector)
    return entry.get("yf_symbol") if entry else None


def get_sector_index_label(sector: str) -> Optional[str]:
    """Return the human-readable NSE label (e.g. 'NIFTY IT')."""
    indices = load_sector_taxonomy().get("sector_indices", {})
    entry = indices.get(sector)
    return entry.get("nse_label") if entry else None


def list_sectors() -> List[str]:
    """All sectors that have at least one symbol mapped."""
    mapping = load_sector_taxonomy()["mapping"]
    sectors = {entry.get("sector") for entry in mapping.values()}
    return sorted(s for s in sectors if s)


def list_sub_sectors() -> List[str]:
    """All sub-sectors present in the mapping."""
    mapping = load_sector_taxonomy()["mapping"]
    subs = {entry.get("sub_sector") for entry in mapping.values()}
    return sorted(s for s in subs if s)


def list_symbols_in_sector(sector: str) -> List[str]:
    mapping = load_sector_taxonomy()["mapping"]
    return sorted(
        sym for sym, entry in mapping.items()
        if entry.get("sector") == sector
    )


def list_symbols_in_sub_sector(sub_sector: str) -> List[str]:
    mapping = load_sector_taxonomy()["mapping"]
    return sorted(
        sym for sym, entry in mapping.items()
        if entry.get("sub_sector") == sub_sector
    )


def get_sector_map() -> Dict[str, str]:
    """
    Backward-compat shim: returns the legacy `{symbol: sector}` shape
    used by services/risk/portfolio_decomposer.SECTOR_MAP.
    """
    return {
        sym: entry.get("sector", "Unknown")
        for sym, entry in load_sector_taxonomy()["mapping"].items()
    }


def get_market_cap_tier_map() -> Dict[str, str]:
    """
    Return {symbol: market_cap_tier} for symbols that have a market_cap_tier
    field in sector_map.yaml (written by auto_classify_sectors.py).
    Only auto-classified symbols carry this field; NIFTY50 symbols
    are covered by the static lists in portfolio_decomposer.py.
    """
    return {
        sym: entry["market_cap_tier"]
        for sym, entry in load_sector_taxonomy()["mapping"].items()
        if entry.get("market_cap_tier")
    }


def list_sector_index_symbols() -> Dict[str, str]:
    """All NIFTY sectoral indices: {sector_name: yf_ticker}."""
    indices = load_sector_taxonomy().get("sector_indices", {})
    return {
        sector: entry.get("yf_symbol")
        for sector, entry in indices.items()
        if entry.get("yf_symbol")
    }


def reload_taxonomy() -> None:
    """Clear the cached taxonomy. Useful for tests or hot-reload."""
    load_sector_taxonomy.cache_clear()
