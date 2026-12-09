"""
Nifty50 Momentum Strategy
--------------------------
Ranks symbols by their 12-month trailing return (momentum factor).
Generates BUY signals for the top-decile performers and SELL for the bottom decile.
Rebalances monthly.

Literature basis: Jegadeesh & Titman (1993); documented on NSE large-caps by
Sehgal & Balakrishnan (2002) and multiple subsequent Indian-market studies.
"""

import logging
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from services.strategies.base import BaseStrategy

logger = logging.getLogger("stoxy.strategy.nifty_momentum")

_LOOKBACK_DAYS = 252        # ~12 months trading days
_SKIP_RECENT_DAYS = 21      # skip last month (reversal effect)
_TOP_DECILE_FRAC = 0.3      # top 30% → BUY
_BOT_DECILE_FRAC = 0.3      # bottom 30% → SELL


class NiftyMomentumStrategy(BaseStrategy):
    name = "nifty_momentum"
    description = (
        "12-month trailing momentum strategy on NSE large-caps. "
        "Ranks by return excluding the most recent month; "
        "buys top 30% performers, avoids bottom 30%."
    )
    rebalance_freq = "monthly"

    def signals(
        self,
        symbol_data: Dict[str, pd.DataFrame],
        **kwargs,
    ) -> List[Dict[str, Any]]:
        scores: Dict[str, float] = {}

        for symbol, df in symbol_data.items():
            if df is None or df.empty:
                continue
            close_col = next(
                (c for c in ["close", "Close", "adj_close"] if c in df.columns), None
            )
            if close_col is None:
                continue
            prices = df[close_col].dropna()
            if len(prices) < _LOOKBACK_DAYS + _SKIP_RECENT_DAYS:
                continue

            # momentum = return from T-lookback to T-skip (skip recent month)
            price_start = float(prices.iloc[-(  _LOOKBACK_DAYS + _SKIP_RECENT_DAYS)])
            price_end   = float(prices.iloc[-_SKIP_RECENT_DAYS])
            if price_start <= 0:
                continue
            scores[symbol] = (price_end - price_start) / price_start

        if not scores:
            return []

        sorted_syms = sorted(scores, key=lambda s: scores[s])
        n = len(sorted_syms)
        top_n = max(1, int(np.ceil(n * _TOP_DECILE_FRAC)))
        bot_n = max(1, int(np.ceil(n * _BOT_DECILE_FRAC)))

        top_set = set(sorted_syms[-top_n:])
        bot_set = set(sorted_syms[:bot_n])

        results = []
        for symbol, raw_score in scores.items():
            if symbol in top_set:
                signal = "BUY"
                norm_score = _normalize(raw_score, min(scores.values()), max(scores.values()))
                reason = f"Top-momentum: 12m return {raw_score*100:.1f}%"
            elif symbol in bot_set:
                signal = "SELL"
                norm_score = 1 - _normalize(raw_score, min(scores.values()), max(scores.values()))
                reason = f"Low-momentum: 12m return {raw_score*100:.1f}%"
            else:
                signal = "HOLD"
                norm_score = 0.5
                reason = f"Mid-momentum: 12m return {raw_score*100:.1f}%"

            results.append({
                "symbol": symbol,
                "signal": signal,
                "score": round(norm_score, 4),
                "reason": reason,
                "strategy": self.name,
                "raw_momentum_pct": round(raw_score * 100, 2),
            })

        return sorted(results, key=lambda x: x["score"], reverse=True)


def _normalize(val: float, lo: float, hi: float) -> float:
    if hi == lo:
        return 0.5
    return float(np.clip((val - lo) / (hi - lo), 0.0, 1.0))
