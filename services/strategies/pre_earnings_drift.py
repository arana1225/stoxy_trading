"""
Pre-Earnings Drift Strategy
-----------------------------
Enter 5 trading days before a known earnings date; exit on the report date.
Rationale: documented announcement-day drift effect — stocks with positive
sentiment / recent upward price action tend to drift upward into earnings.

Signal: BUY 5d before earnings, strength weighted by sentiment score and
        recent price momentum. SELL (close position) on earnings date.

Literature: Ball & Brown (1968); Bernard & Thomas (1989); Chiang et al. (2011)
on Indian results-day drift.
"""

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from services.strategies.base import BaseStrategy

logger = logging.getLogger("stoxy.strategy.pre_earnings_drift")

_ENTRY_DAYS_BEFORE = 5     # enter N days before earnings
_MIN_SENTIMENT_SCORE = 0.0  # only enter if sentiment is non-negative
_MOMENTUM_WINDOW = 10       # 10d momentum filter


class PreEarningsDriftStrategy(BaseStrategy):
    name = "pre_earnings_drift"
    description = (
        "Enter 5 trading days before known earnings dates. "
        "Signal strength weighted by sentiment score and 10d momentum. "
        "Exit on report date."
    )
    rebalance_freq = "daily"

    def signals(
        self,
        symbol_data: Dict[str, pd.DataFrame],
        earnings_dates: Optional[Dict[str, str]] = None,  # {symbol: "YYYY-MM-DD"}
        **kwargs,
    ) -> List[Dict[str, Any]]:
        """
        earnings_dates: optional dict of {symbol: next_earnings_date_str}.
        If not provided, signals will be empty (strategy needs upcoming dates).
        """
        if not earnings_dates:
            return []

        today = datetime.now().date()
        results = []

        for symbol, df in symbol_data.items():
            earnings_str = earnings_dates.get(symbol)
            if not earnings_str:
                continue

            try:
                earnings_date = datetime.strptime(earnings_str, "%Y-%m-%d").date()
            except (ValueError, TypeError):
                continue

            days_to_earnings = (earnings_date - today).days

            if not (0 <= days_to_earnings <= _ENTRY_DAYS_BEFORE):
                # Outside the entry/exit window
                continue

            if df is None or df.empty:
                continue

            close_col = next(
                (c for c in ["close", "Close", "adj_close"] if c in df.columns), None
            )
            if close_col is None:
                continue
            prices = df[close_col].dropna()

            # Momentum filter
            momentum = 0.0
            if len(prices) >= _MOMENTUM_WINDOW + 1:
                p_start = float(prices.iloc[-_MOMENTUM_WINDOW - 1])
                p_end = float(prices.iloc[-1])
                if p_start > 0:
                    momentum = (p_end - p_start) / p_start

            # Sentiment
            sent_col = next(
                (c for c in df.columns if "sentiment_score" in c), None
            )
            sentiment = 0.0
            if sent_col and not df.empty:
                raw = df[sent_col].iloc[-1]
                try:
                    sentiment = float(raw) if np.isfinite(float(raw)) else 0.0
                except (TypeError, ValueError):
                    sentiment = 0.0

            if sentiment < _MIN_SENTIMENT_SCORE and momentum < 0:
                # Both sentiment and momentum are negative — skip
                continue

            if days_to_earnings == 0:
                signal = "SELL"
                score = 1.0
                reason = f"Earnings today ({earnings_str}) — exit position"
            else:
                signal = "BUY"
                # Score = blend of proximity, sentiment, momentum
                proximity_score = 1.0 - (days_to_earnings / (_ENTRY_DAYS_BEFORE + 1))
                sent_score = float(np.clip((sentiment + 1) / 2, 0, 1))
                mom_score = float(np.clip(momentum * 10 + 0.5, 0, 1))
                score = float(np.clip(0.4 * proximity_score + 0.3 * sent_score + 0.3 * mom_score, 0.0, 1.0))
                reason = (
                    f"Pre-earnings drift: {days_to_earnings}d to earnings ({earnings_str}), "
                    f"sentiment={sentiment:.2f}, momentum={momentum*100:.1f}%"
                )

            results.append({
                "symbol": symbol,
                "signal": signal,
                "score": round(score, 4),
                "reason": reason,
                "strategy": self.name,
                "earnings_date": earnings_str,
                "days_to_earnings": days_to_earnings,
                "sentiment_score": round(sentiment, 4),
                "momentum_10d_pct": round(momentum * 100, 2),
            })

        return sorted(results, key=lambda x: x["score"], reverse=True)
