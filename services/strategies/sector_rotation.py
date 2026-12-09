"""
Sector Rotation Strategy
-------------------------
Ranks the 11 GICS-aligned sectors present in the NIFTY50 universe by their
3-month (63-trading-day) return. Top 3 sectors → BUY for all constituent
symbols; bottom 3 sectors → AVOID; middle 5 → HOLD.

Sector return source (in priority order):
  1. Real NIFTY sectoral index 3m return (from OHLCV parquet written by
     fetch_sector_indices). Preferred — eliminates stock-selection noise.
  2. Equal-weight average of constituent stock 3m returns (fallback when
     the index parquet is absent or stale).

The `data_source` field in each signal dict records which source was used:
  "sector_index"               — real NIFTY sectoral index
  "equal_weight_constituents"  — constituent average fallback

Rebalances monthly.

Literature basis: Moskowitz & Grinblatt (1999) — industry momentum accounts
for a large fraction of individual-stock momentum. Faber (2007) — tactical
asset allocation via sector rotation improves Sharpe on US data; same
cross-sectional ranking principle applies on NSE large-cap sectors.

Notes
-----
- Sector membership comes from `SECTOR_MAP` in portfolio_decomposer (same
  source of truth — no duplication).
- When a sector has < 2 symbols with enough history it is excluded from
  ranking; its symbols receive HOLD signals.
- Score is normalized within the BUY / AVOID pools so the API can rank
  within-pool strength.
"""

import logging
import os
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from services.strategies.base import BaseStrategy
from services.risk.portfolio_decomposer import SECTOR_MAP

logger = logging.getLogger("stoxy.strategy.sector_rotation")

_LOOKBACK_DAYS   = 63    # ~3 months of trading days
_TOP_N_SECTORS   = 3
_BOT_N_SECTORS   = 3
_MIN_SYMBOLS_PER_SECTOR = 2   # sectors with fewer symbols are excluded


def _load_sector_index_3m_return(sector: str, cfg: Optional[dict] = None) -> Optional[float]:
    """
    Read the real NIFTY sectoral index parquet and return the 3-month
    (63-trading-day) simple return for that sector.

    Returns None when the parquet is missing, stale (< 63 rows), or the
    sector has no index defined — caller falls back to equal-weight avg.
    """
    try:
        from core.config import load_stocks_config
        from core.sector_taxonomy import get_sector_index_symbol

        yf_symbol = get_sector_index_symbol(sector)
        if not yf_symbol:
            return None

        cfg = cfg or load_stocks_config()
        file_key = yf_symbol.lstrip("^")
        ohlcv_dir = os.path.join(cfg["output_dir"], "ohlcv_raw")
        path = os.path.join(ohlcv_dir, f"{file_key}_ohlcv.parquet")
        if not os.path.isfile(path):
            return None

        # Cross-contamination guard: a wrong-index fetch (one index file holding
        # another's series) is a plausible-but-wrong return no magnitude check can
        # catch. If flagged, ignore the index so the strategy can't rank on the
        # wrong sector — same guard the /sectors rotation service uses.
        from services.sectors.sector_service import _contaminated_index_symbols
        if file_key in _contaminated_index_symbols(ohlcv_dir):
            logger.warning(
                "sector_rotation: %s index %s flagged contaminated — ignoring index",
                sector, yf_symbol)
            return None

        df = pd.read_parquet(path, columns=["Date", "close"])
        df["Date"] = pd.to_datetime(df["Date"])
        df = df.dropna(subset=["Date", "close"]).sort_values("Date").reset_index(drop=True)

        # Drop corrupt EOD bars (transient yfinance routing glitch writes ~4x
        # spikes / ~50% crashes) before computing the return — same guard the
        # /sectors rotation service uses, so the strategy can't BUY on garbage.
        from services.sectors.sector_service import _sanitize_index_close, _MAX_PLAUSIBLE_3M
        df = _sanitize_index_close(df)

        if len(df) < _LOOKBACK_DAYS + 1:
            return None

        p_start = float(df["close"].iloc[-_LOOKBACK_DAYS - 1])
        p_end   = float(df["close"].iloc[-1])
        if p_start <= 0:
            return None
        ret = (p_end - p_start) / p_start
        if abs(ret) > _MAX_PLAUSIBLE_3M:
            logger.warning(
                "sector_rotation: %s 3m return %.1f%% implausible — ignoring index", sector, ret * 100)
            return None
        return ret

    except Exception as exc:
        logger.debug("_load_sector_index_3m_return(%s) failed: %s", sector, exc)
        return None


class SectorRotationStrategy(BaseStrategy):
    name = "sector_rotation"
    description = (
        "Monthly sector rotation on NIFTY50 constituents. "
        "Ranks 11 sectors by 3-month equal-weight return; "
        "BUY symbols in top-3 sectors, AVOID in bottom-3."
    )
    rebalance_freq = "monthly"

    def signals(
        self,
        symbol_data: Dict[str, pd.DataFrame],
        **kwargs,
    ) -> List[Dict[str, Any]]:
        # Step 1 — compute 3-month return per symbol
        sym_return: Dict[str, float] = {}
        for symbol, df in symbol_data.items():
            if df is None or df.empty:
                continue
            close_col = next(
                (c for c in ["close", "Close", "adj_close"] if c in df.columns), None
            )
            if close_col is None:
                continue
            prices = df[close_col].dropna()
            if len(prices) < _LOOKBACK_DAYS + 1:
                continue
            p_start = float(prices.iloc[-_LOOKBACK_DAYS - 1])
            p_end   = float(prices.iloc[-1])
            if p_start <= 0:
                continue
            sym_return[symbol] = (p_end - p_start) / p_start

        if not sym_return:
            return []

        # Step 2 — build sector 3m return: real index preferred, equal-weight fallback
        sector_returns: Dict[str, List[float]] = {}
        for sym, ret in sym_return.items():
            sector = SECTOR_MAP.get(sym, "Unknown")
            sector_returns.setdefault(sector, []).append(ret)

        # collect equal-weight averages for sectors with enough constituents
        sector_ew: Dict[str, float] = {
            sec: float(np.mean(rets))
            for sec, rets in sector_returns.items()
            if len(rets) >= _MIN_SYMBOLS_PER_SECTOR
        }

        if not sector_ew:
            return []

        # prefer real NIFTY sectoral index return; fall back to equal-weight
        sector_avg: Dict[str, float] = {}
        sector_data_source: Dict[str, str] = {}
        for sec in sector_ew:
            idx_ret = _load_sector_index_3m_return(sec)
            if idx_ret is not None:
                sector_avg[sec] = idx_ret
                sector_data_source[sec] = "sector_index"
            else:
                sector_avg[sec] = sector_ew[sec]
                sector_data_source[sec] = "equal_weight_constituents"

        # Step 3 — rank sectors
        ranked = sorted(sector_avg, key=lambda s: sector_avg[s], reverse=True)
        n = len(ranked)
        top_n = min(_TOP_N_SECTORS, n // 2)
        bot_n = min(_BOT_N_SECTORS, n // 2)

        top_sectors = set(ranked[:top_n])
        bot_sectors = set(ranked[n - bot_n:])

        top_ret_vals = [sector_avg[s] for s in top_sectors]
        bot_ret_vals = [sector_avg[s] for s in bot_sectors]
        top_lo, top_hi = (min(top_ret_vals), max(top_ret_vals)) if top_ret_vals else (0, 1)
        bot_lo, bot_hi = (min(bot_ret_vals), max(bot_ret_vals)) if bot_ret_vals else (0, 1)

        # Step 4 — emit symbol-level signals
        results = []
        for sym, ret in sym_return.items():
            sector = SECTOR_MAP.get(sym, "Unknown")
            sec_ret = sector_avg.get(sector)

            if sec_ret is None:
                signal = "HOLD"
                score  = 0.5
                reason = f"Sector '{sector}' excluded (< {_MIN_SYMBOLS_PER_SECTOR} symbols with data)"
            elif sector in top_sectors:
                signal = "BUY"
                score  = _normalize(sec_ret, top_lo, top_hi)
                reason = (
                    f"Sector '{sector}' top-{top_n}: 3m sector return {sec_ret*100:.1f}%, "
                    f"sym return {ret*100:.1f}%"
                )
            elif sector in bot_sectors:
                signal = "AVOID"
                score  = 1.0 - _normalize(sec_ret, bot_lo, bot_hi)
                reason = (
                    f"Sector '{sector}' bottom-{bot_n}: 3m sector return {sec_ret*100:.1f}%, "
                    f"sym return {ret*100:.1f}%"
                )
            else:
                signal = "HOLD"
                score  = 0.5
                reason = f"Sector '{sector}' middle-rank: 3m sector return {sec_ret*100:.1f}%"

            results.append({
                "symbol":            sym,
                "signal":            signal,
                "score":             round(score, 4),
                "reason":            reason,
                "strategy":          self.name,
                "sector":            SECTOR_MAP.get(sym, "Unknown"),
                "sector_return_3m_pct": round(sec_ret * 100, 2) if sec_ret is not None else None,
                "symbol_return_3m_pct": round(ret * 100, 2),
                "data_source":       sector_data_source.get(sector, "equal_weight_constituents"),
            })

        return sorted(results, key=lambda x: x["score"], reverse=True)


def _normalize(val: float, lo: float, hi: float) -> float:
    if hi == lo:
        return 0.5
    return float(np.clip((val - lo) / (hi - lo), 0.0, 1.0))
