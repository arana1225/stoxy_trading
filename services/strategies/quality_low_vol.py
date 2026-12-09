"""
Quality + Low-Volatility Strategy
-----------------------------------
Combines two well-documented defensive factors:

  • Quality  — Return on Equity (ROE) in the top quartile of the current
               universe, sourced from `fund_return_on_equity` in the feature
               parquet (forward-filled from the last available quarterly report).

  • Low-Vol  — 21-day realized volatility in the bottom quartile of the
               current universe, sourced from the `volatility` column in the
               feature parquet.

Signal logic
  BUY    : ROE ≥ Q75 threshold AND vol ≤ Q25 threshold (both conditions met)
  HOLD   : one condition met but not both
  SELL   : vol in top quartile AND ROE in bottom quartile (low quality + high risk)
  HOLD   : everything else

Rebalances weekly.

Literature basis: Asness, Frazzini & Pedersen (2019) "Quality Minus Junk";
Baker, Bradley & Wurgler (2011) "Benchmarks as Limits to Arbitrage" for low-vol
anomaly. Both effects are documented on NSE large-caps by SEBI/AMFI academic
survey (2022).

Notes
-----
- `fund_return_on_equity` is a lagged fundamental — not a lookahead risk.
  The column is produced by `build_fundamental_features.py` with a mandatory
  fill from the last available quarterly figure.
- Cross-sectional quartiles are computed across all symbols in the batch so
  thresholds adapt to the current universe distribution.
- Symbols with NaN on either input column emit HOLD with a note.
"""

import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from services.strategies.base import BaseStrategy

logger = logging.getLogger("stoxy.strategy.quality_low_vol")

_VOL_WINDOW = 21   # days for realized-vol lookback (must match features pipeline)


class QualityLowVolStrategy(BaseStrategy):
    name = "quality_low_vol"
    description = (
        "Weekly quality + low-vol defensive strategy. "
        "BUY when ROE is top-quartile AND realized-vol is bottom-quartile; "
        "SELL when low ROE AND high vol."
    )
    rebalance_freq = "weekly"

    def signals(
        self,
        symbol_data: Dict[str, pd.DataFrame],
        **kwargs,
    ) -> List[Dict[str, Any]]:
        # Step 1 — extract latest ROE and realized vol per symbol
        sym_roe:  Dict[str, Optional[float]] = {}
        sym_vol:  Dict[str, Optional[float]] = {}

        for symbol, df in symbol_data.items():
            if df is None or df.empty:
                sym_roe[symbol] = None
                sym_vol[symbol] = None
                continue

            # ROE: latest non-null value (fund column is forward-filled in features)
            roe = None
            if "fund_return_on_equity" in df.columns:
                roe_series = df["fund_return_on_equity"].dropna()
                if not roe_series.empty:
                    roe = float(roe_series.iloc[-1])

            # Realized vol: prefer pre-computed 'volatility' column, fallback to
            # computing from close prices over the last _VOL_WINDOW rows
            vol = None
            if "volatility" in df.columns:
                vol_series = df["volatility"].dropna()
                if not vol_series.empty:
                    vol = float(vol_series.iloc[-1])
            else:
                close_col = next(
                    (c for c in ["close", "Close", "adj_close"] if c in df.columns), None
                )
                if close_col is not None:
                    prices = df[close_col].dropna()
                    if len(prices) >= _VOL_WINDOW + 1:
                        log_ret = np.log(
                            prices.iloc[-_VOL_WINDOW:].values /
                            prices.iloc[-_VOL_WINDOW - 1:-1].values
                        )
                        vol = float(np.std(log_ret, ddof=1))

            sym_roe[symbol] = roe
            sym_vol[symbol] = vol

        # Step 2 — cross-sectional quartile thresholds (exclude NaN symbols)
        valid_roe = [v for v in sym_roe.values() if v is not None]
        valid_vol = [v for v in sym_vol.values() if v is not None]

        if not valid_roe or not valid_vol:
            return []

        roe_q75 = float(np.percentile(valid_roe, 75))   # top quartile threshold
        roe_q25 = float(np.percentile(valid_roe, 25))   # bottom quartile threshold
        vol_q25 = float(np.percentile(valid_vol, 25))   # low-vol threshold (bottom Q)
        vol_q75 = float(np.percentile(valid_vol, 75))   # high-vol threshold (top Q)

        # Step 3 — emit signals
        results = []
        for symbol in sym_roe:
            roe = sym_roe[symbol]
            vol = sym_vol[symbol]

            if roe is None or vol is None:
                results.append({
                    "symbol":            symbol,
                    "signal":            "HOLD",
                    "score":             0.5,
                    "reason":            "Insufficient data (ROE or vol missing)",
                    "strategy":          self.name,
                    "roe":               None,
                    "vol_21d":           None,
                    "roe_q75_threshold": round(roe_q75, 4),
                    "roe_q25_threshold": round(roe_q25, 4),
                    "vol_q25_threshold": round(vol_q25, 4),
                    "vol_q75_threshold": round(vol_q75, 4),
                })
                continue

            high_quality  = roe >= roe_q75
            low_vol_flag  = vol <= vol_q25
            low_quality   = roe < roe_q25
            high_vol_flag = vol > vol_q75

            if high_quality and low_vol_flag:
                signal = "BUY"
                roe_norm = _normalize(roe, roe_q75, max(valid_roe))
                vol_norm = _normalize(vol_q25 - vol, 0, vol_q25)
                score = float(np.clip(0.5 * roe_norm + 0.5 * vol_norm, 0.6, 1.0))
                reason = (
                    f"Quality+LowVol: ROE={roe*100:.1f}% (≥Q75={roe_q75*100:.1f}%), "
                    f"21d_vol={vol:.2f} (≤Q25={vol_q25:.2f})"
                )
            elif low_quality and high_vol_flag:
                signal = "SELL"
                roe_inv = _normalize(roe_q25 - roe, 0, roe_q25)
                vol_fwd = _normalize(vol - vol_q75, 0, max(valid_vol) - vol_q75)
                score = float(np.clip(0.5 * roe_inv + 0.5 * vol_fwd, 0.6, 1.0))
                reason = (
                    f"Low-quality+HighVol: ROE={roe*100:.1f}% (<Q25={roe_q25*100:.1f}%), "
                    f"21d_vol={vol:.2f} (>Q75={vol_q75:.2f})"
                )
            elif high_quality or low_vol_flag:
                signal = "HOLD"
                score = 0.6
                part = "High-quality" if high_quality else "Low-vol"
                reason = f"{part} only (one factor met)"
            else:
                signal = "HOLD"
                score = 0.5
                reason = (
                    f"Neutral: ROE={roe*100:.1f}%, 21d_vol={vol:.2f}"
                )

            results.append({
                "symbol":            symbol,
                "signal":            signal,
                "score":             round(score, 4),
                "reason":            reason,
                "strategy":          self.name,
                "roe":               round(roe, 4),
                "vol_21d":           round(vol, 4),
                "roe_q75_threshold": round(roe_q75, 4),
                "roe_q25_threshold": round(roe_q25, 4),
                "vol_q25_threshold": round(vol_q25, 4),
                "vol_q75_threshold": round(vol_q75, 4),
            })

        return sorted(results, key=lambda x: x["score"], reverse=True)


def _normalize(val: float, lo: float, hi: float) -> float:
    if hi <= lo:
        return 0.5
    return float(np.clip((val - lo) / (hi - lo), 0.0, 1.0))
