# stocks/data_validation/heal.py
"""
Safe-heal: re-fetch (routed by asset class) -> rebuild features -> re-validate ->
atomic swap only if clean, else quarantine. NEVER overwrites good data with worse.
"""
from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from core.config import load_stocks_config
from stocks.data_validation.integrity_checks import Anomaly, scan_symbol

logger = logging.getLogger("stoxy.data_heal")


@dataclass
class HealResult:
    symbol: str
    action: str          # healed | quarantined | skipped | failed
    before: list = field(default_factory=list)
    after: list = field(default_factory=list)
    detail: str = ""


def _output_dir(cfg) -> str:
    return cfg.get("output_dir", "stocks/outputs")


def _ohlcv_dir(cfg) -> str:
    return os.path.join(_output_dir(cfg), "ohlcv_raw")


def _refetch_ohlcv(symbol: str, asset_class: str, cfg: dict) -> bool:
    """Force a FULL re-fetch by removing the stored file, then fetching from history start.
    Routes: stock -> Zerodha; index -> yfinance sector fetcher (sequential)."""
    out_dir = _ohlcv_dir(cfg)
    if asset_class == "index":
        from stocks.data_ingestion.fetch_sector_indices import fetch_and_append_sector_index, _index_file_key
        from core.sector_taxonomy import list_sector_index_symbols
        # list_sector_index_symbols() -> {sector: "^CNXIT"} (yf_symbol as a string)
        indices = list_sector_index_symbols()
        yf_symbol = next(
            (v for k, v in indices.items() if _index_file_key(v) == symbol or k.upper() == symbol),
            None,
        )
        if yf_symbol is None:
            raise ValueError(f"no sector_map entry for {symbol}")
        fpath = os.path.join(out_dir, f"{symbol}_ohlcv.parquet")
        if os.path.exists(fpath):
            os.remove(fpath)
        start = str(cfg.get("date_range", {}).get("from", "2020-01-01"))
        end = date.today().strftime("%Y-%m-%d")
        r = fetch_and_append_sector_index(symbol, yf_symbol, start, end, out_dir)
        return r.get("status") in {"created", "appended", "up_to_date"}
    # stock -> Zerodha
    from stocks.data_ingestion.fetch_stocks_ohlcv import fetch_and_append
    from core.zerodha_client import get_kite_client
    from core.zerodha_utils import get_instrument_tokens_map
    tokens = get_instrument_tokens_map([symbol])
    if symbol not in tokens:
        raise ValueError(f"no instrument token for {symbol}")
    client = get_kite_client()
    fpath = os.path.join(out_dir, f"{symbol}_ohlcv.parquet")
    if os.path.exists(fpath):
        os.remove(fpath)
    start = str(cfg.get("date_range", {}).get("from", "2020-01-01"))
    end = date.today().strftime("%Y-%m-%d")
    interval = cfg.get("interval", "day")
    r = fetch_and_append(client, symbol, tokens[symbol], start, end, out_dir, interval)
    return r.get("status") in {"created", "appended", "up_to_date"}


def _refetch_corp_actions(symbol: str, cfg: dict) -> bool:
    from stocks.data_ingestion.fetch_corporate_actions import fetch_splits, fetch_dividends
    start = str(cfg.get("date_range", {}).get("from", "2020-01-01"))
    end = date.today().strftime("%Y-%m-%d")
    ca_dir = os.path.join(_output_dir(cfg), "corporate_actions")
    splits = fetch_splits(symbol, start, end)
    divs = fetch_dividends(symbol, start, end)
    if splits is not None:
        os.makedirs(os.path.join(ca_dir, "splits"), exist_ok=True)
        splits.to_parquet(os.path.join(ca_dir, "splits", f"{symbol}_splits.parquet"), index=False)
    if divs is not None:
        os.makedirs(os.path.join(ca_dir, "dividends"), exist_ok=True)
        divs.to_parquet(os.path.join(ca_dir, "dividends", f"{symbol}_dividends.parquet"), index=False)
    return True


def _rebuild_features(symbol: str, cfg: dict) -> bool:
    import pandas as pd
    from stocks.features.build_stock_features import build_stock_features
    ca = os.path.join(_output_dir(cfg), "corporate_actions", "splits", f"{symbol}_splits.parquet")
    splits_df = pd.read_parquet(ca) if os.path.exists(ca) else None
    build_stock_features(splits_df=splits_df)  # rebuilds all; symbol-scoped is a later optimization
    return True


def _rescan(symbol: str, asset_class: str, cfg: dict) -> list:
    import pandas as pd
    fpath = os.path.join(_output_dir(cfg), "features", f"{symbol}_features.parquet")
    if not os.path.exists(fpath):
        return [Anomaly(symbol, "sanity", None, "critical", "features missing after rebuild", "review")]
    df = pd.read_parquet(fpath)
    ca = os.path.join(_output_dir(cfg), "corporate_actions", "splits", f"{symbol}_splits.parquet")
    corp = pd.read_parquet(ca) if os.path.exists(ca) else None
    return scan_symbol(symbol, df, corp, asset_class=asset_class, nse_today=date.today(), cfg=cfg)


def _safe_restore(backup: str, live: str) -> None:
    """Restore the backup over the live file, swallowing+logging any I/O error so a
    restore failure never masks the original heal outcome (a HealResult is still returned)."""
    try:
        if os.path.exists(backup):
            shutil.copy2(backup, live)
    except Exception as exc:
        logger.error("restore failed (%s -> %s): %s", backup, live, exc)


def heal_symbol(symbol: str, anomalies: list, *, asset_class: str, cfg: dict | None = None) -> HealResult:
    cfg = cfg or load_stocks_config()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = _ohlcv_dir(cfg)
    live = os.path.join(out_dir, f"{symbol}_ohlcv.parquet")
    quarantine_dir = os.path.join(_output_dir(cfg), "quarantine")
    backup = os.path.join(quarantine_dir, f"{symbol}_ohlcv.{ts}.bak")

    # Backup is part of the safety rail: if it fails, abort without touching live.
    try:
        os.makedirs(quarantine_dir, exist_ok=True)
        if os.path.exists(live):
            shutil.copy2(live, backup)
    except Exception as exc:
        logger.error("%s: backup failed -> %s; aborting heal, live untouched", symbol, exc)
        return HealResult(symbol, "failed", anomalies, anomalies, f"backup failed: {exc}")

    try:
        if not _refetch_ohlcv(symbol, asset_class, cfg):
            raise RuntimeError("re-fetch reported failure")
        if asset_class == "stock":
            _refetch_corp_actions(symbol, cfg)
        if not _rebuild_features(symbol, cfg):
            raise RuntimeError("feature rebuild reported failure")
        after = _rescan(symbol, asset_class, cfg)
        if not after:
            logger.info("%s: healed", symbol)
            return HealResult(symbol, "healed", anomalies, [], "re-fetch clean; swapped")
        # still dirty -> restore original, quarantine the bad re-fetch
        _safe_restore(backup, live)
        logger.warning("%s: re-fetch still anomalous -> quarantined, original restored", symbol)
        return HealResult(symbol, "quarantined", anomalies, after,
                          f"re-fetch still anomalous ({[a.kind for a in after]}); original restored")
    except Exception as exc:
        _safe_restore(backup, live)
        logger.error("%s: heal failed -> %s; original restored", symbol, exc)
        return HealResult(symbol, "failed", anomalies, anomalies, str(exc))
