"""
Mid-cap Mean Reversion Strategy
---------------------------------
Entry: 5-day return below 1st quartile AND RSI(14) < 30 → BUY (oversold mean-reversion)
Exit:  RSI(14) > 50 OR 5-day return since entry > 5% → SELL

Literature basis: DeBondt & Thaler (1985); Antoniou et al. (2007) on Indian
mid-caps; widely observed in NSE mid-cap universe.
"""

import logging
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from services.strategies.base import BaseStrategy

logger = logging.getLogger("stoxy.strategy.mean_reversion")

_RSI_PERIOD = 14
_RETURN_WINDOW = 5
_RSI_ENTRY = 30.0
_RSI_EXIT = 50.0
_LOOKBACK_QUANTILE_DAYS = 252   # use 1y of data to compute 1st quartile


def _rsi(prices: pd.Series, period: int = 14) -> float:
    delta = prices.diff().dropna()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi_series = 100 - (100 / (1 + rs))
    return float(rsi_series.iloc[-1]) if not rsi_series.empty else 50.0


class MidcapMeanReversionStrategy(BaseStrategy):
    name = "mean_reversion"
    description = (
        "Oversold mean-reversion for NSE mid-caps. "
        "Enters when 5d return < 1st quartile AND RSI(14) < 30. "
        "Exits when RSI > 50."
    )
    rebalance_freq = "daily"

    def signals(
        self,
        symbol_data: Dict[str, pd.DataFrame],
        **kwargs,
    ) -> List[Dict[str, Any]]:
        results = []

        # Compute 1st-quartile threshold across all symbols for 5d return
        all_5d_returns = []
        symbol_5d: Dict[str, float] = {}
        symbol_rsi: Dict[str, float] = {}

        for symbol, df in symbol_data.items():
            if df is None or df.empty:
                continue
            close_col = next(
                (c for c in ["close", "Close", "adj_close"] if c in df.columns), None
            )
            if close_col is None:
                continue
            prices = df[close_col].dropna()
            if len(prices) < max(_RSI_PERIOD + 1, _RETURN_WINDOW + 1):
                continue

            ret_5d = float((prices.iloc[-1] - prices.iloc[-_RETURN_WINDOW - 1]) / prices.iloc[-_RETURN_WINDOW - 1])
            rsi_val = _rsi(prices.iloc[-_LOOKBACK_QUANTILE_DAYS:], _RSI_PERIOD)

            symbol_5d[symbol] = ret_5d
            symbol_rsi[symbol] = rsi_val
            all_5d_returns.append(ret_5d)

        if not all_5d_returns:
            return []

        q1_threshold = float(np.percentile(all_5d_returns, 25))

        for symbol in symbol_5d:
            ret = symbol_5d[symbol]
            rsi = symbol_rsi[symbol]

            if ret < q1_threshold and rsi < _RSI_ENTRY:
                signal = "BUY"
                # score: lower RSI + lower return = stronger signal
                rsi_norm = max(0.0, (_RSI_ENTRY - rsi) / _RSI_ENTRY)
                ret_norm = max(0.0, (q1_threshold - ret) / abs(q1_threshold + 1e-9))
                score = float(np.clip(0.5 * rsi_norm + 0.5 * ret_norm, 0.0, 1.0))
                reason = f"Oversold: 5d_ret={ret*100:.1f}% (Q1={q1_threshold*100:.1f}%), RSI={rsi:.1f}"
            elif rsi > _RSI_EXIT:
                signal = "SELL"
                score = round(min(1.0, (rsi - _RSI_EXIT) / 50.0), 4)
                reason = f"RSI exit: RSI={rsi:.1f} > {_RSI_EXIT}"
            else:
                signal = "HOLD"
                score = 0.5
                reason = f"Neutral: 5d_ret={ret*100:.1f}%, RSI={rsi:.1f}"

            results.append({
                "symbol": symbol,
                "signal": signal,
                "score": round(score, 4),
                "reason": reason,
                "strategy": self.name,
                "rsi": round(rsi, 2),
                "return_5d_pct": round(ret * 100, 2),
                "q1_threshold_pct": round(q1_threshold * 100, 2),
            })

        return sorted(results, key=lambda x: x["score"], reverse=True)
