"""
Entry-Context Scorer — P1.9
----------------------------

Answers: "where in the statistical landscape is this entry?"

Purely descriptive — never emits a directional prediction or investment
recommendation. All framing is information, not instruction.

`score_entry(symbol)` returns:
  symbol                 : str
  price                  : latest close price
  price_52w_range_pct    : 0–100 — 0 = at 52w low, 100 = at 52w high
  price_vs_sma_200_pct   : % above/below 200-day SMA (None if unavailable)
  rsi_14                 : last RSI value
  rsi_label              : "overbought" | "neutral" | "oversold" | "unavailable"
  atr_14                 : last ATR value (in INR)
  atr_pct_of_price       : ATR as % of price (volatility context)
  regime                 : "HIGH_VOL" | "TRENDING" | "SIDEWAYS" | "UNKNOWN"
  strategy_agreement     : {buy_count, sell_count, neutral_count, total_strategies}
  consensus              : "bullish" | "bearish" | "neutral" | "mixed"
  note                   : plain-English descriptive summary (no directives)
  data_freshness         : last feature date
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

logger = logging.getLogger("stoxy.assistant.entry_score")

_REPO_ROOT = Path(__file__).parent.parent.parent

_RSI_OVERBOUGHT = 70.0
_RSI_OVERSOLD   = 30.0
_RANGE_WINDOW   = 252   # ~1 year of trading days for 52-week range


def _load_features(symbol: str, features_dir: Path) -> Optional[pd.DataFrame]:
    for fname in [f"{symbol}_features.parquet", f"{symbol}_with_sentiment.parquet"]:
        path = features_dir / fname
        if path.exists():
            try:
                df = pd.read_parquet(str(path))
                df["date"] = pd.to_datetime(df.get("date", df.index), errors="coerce")
                df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
                return df
            except Exception as exc:
                logger.debug("_load_features(%s): %s", symbol, exc)
    return None


def _price_range_percentile(df: pd.DataFrame, window: int = _RANGE_WINDOW) -> Optional[float]:
    """Where is the latest close within the last `window`-row price range? 0–100."""
    if "close" not in df.columns:
        return None
    tail = df["close"].dropna().tail(window)
    if len(tail) < 10:
        return None
    lo, hi = float(tail.min()), float(tail.max())
    if hi <= lo:
        return 50.0
    return round((float(tail.iloc[-1]) - lo) / (hi - lo) * 100, 1)


def _price_vs_sma200(df: pd.DataFrame) -> Optional[float]:
    """Current close vs 200-day SMA as a percentage."""
    if "close" not in df.columns:
        return None
    close = df["close"].dropna()
    if len(close) < 60:
        return None
    sma200 = float(close.tail(200).mean())
    if sma200 <= 0:
        return None
    return round((float(close.iloc[-1]) / sma200 - 1.0) * 100, 2)


def _rsi_label(rsi: Optional[float]) -> str:
    if rsi is None or np.isnan(rsi):
        return "unavailable"
    if rsi >= _RSI_OVERBOUGHT:
        return "overbought"
    if rsi <= _RSI_OVERSOLD:
        return "oversold"
    return "neutral"


def _get_strategy_agreement(symbol: str) -> Dict[str, Any]:
    """Run all strategies for this symbol and tally BUY/SELL/NEUTRAL signals."""
    buy_count = sell_count = neutral_count = 0
    try:
        from services.strategies.runner import get_all_strategy_signals
        all_results = get_all_strategy_signals(symbols=[symbol])
        for result in all_results:
            if "error" in result:
                continue
            for sig in result.get("signals", []):
                if str(sig.get("symbol", "")).upper() != symbol.upper():
                    continue
                signal_val = str(sig.get("signal", "")).upper()
                if signal_val == "BUY":
                    buy_count += 1
                elif signal_val == "SELL":
                    sell_count += 1
                else:
                    neutral_count += 1
    except Exception as exc:
        logger.debug("_get_strategy_agreement(%s): %s", symbol, exc)

    total = buy_count + sell_count + neutral_count
    if total == 0:
        consensus = "unavailable"
    elif buy_count > sell_count and buy_count > neutral_count:
        consensus = "bullish"
    elif sell_count > buy_count and sell_count > neutral_count:
        consensus = "bearish"
    elif buy_count == sell_count and buy_count > 0:
        consensus = "mixed"
    else:
        consensus = "neutral"

    return {
        "buy_count": buy_count,
        "sell_count": sell_count,
        "neutral_count": neutral_count,
        "total_strategies": total,
        "consensus": consensus,
    }


def _build_note(
    *,
    symbol: str,
    price: float,
    range_pct: Optional[float],
    rsi: Optional[float],
    rsi_lbl: str,
    regime: str,
    strategy_agreement: Dict[str, Any],
    atr_pct: Optional[float],
) -> str:
    """Compose a plain-English descriptive note — no directives, no predictions."""
    parts: list[str] = []

    if range_pct is not None:
        if range_pct >= 80:
            parts.append(
                f"{symbol} is trading near the top of its 52-week range ({range_pct:.0f}th percentile)."
            )
        elif range_pct <= 20:
            parts.append(
                f"{symbol} is trading near the bottom of its 52-week range ({range_pct:.0f}th percentile)."
            )
        else:
            parts.append(
                f"{symbol} is at the {range_pct:.0f}th percentile of its 52-week range."
            )

    if rsi_lbl == "overbought":
        parts.append(f"RSI({rsi:.0f}) is in overbought territory.")
    elif rsi_lbl == "oversold":
        parts.append(f"RSI({rsi:.0f}) is in oversold territory.")
    elif rsi_lbl == "neutral" and rsi is not None:
        parts.append(f"RSI is neutral at {rsi:.0f}.")

    regime_map = {
        "HIGH_VOL": "high-volatility",
        "TRENDING": "trending",
        "SIDEWAYS": "sideways / range-bound",
    }
    parts.append(f"Market regime is {regime_map.get(regime, regime.lower())}.")

    if atr_pct is not None:
        parts.append(f"Daily average range is {atr_pct:.1f}% of price.")

    sa = strategy_agreement
    total = sa.get("total_strategies", 0)
    if total > 0:
        b, s, n = sa["buy_count"], sa["sell_count"], sa["neutral_count"]
        parts.append(
            f"Rule-based strategy library: {b} signal(s) aligned, "
            f"{s} opposing, {n} neutral (out of {total} strategies)."
        )

    return " ".join(parts)


def score_entry(symbol: str, *, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Return descriptive entry-context for `symbol`.

    This is purely observational — it describes where the stock is in statistical
    space. It does NOT predict direction or recommend any action.

    Parameters
    ----------
    symbol : NSE ticker (e.g. 'RELIANCE')
    cfg    : stocks config dict (loaded from yaml if None)

    Returns
    -------
    dict — all fields described in the module docstring.
    """
    symbol = symbol.upper()

    if cfg is None:
        try:
            from core.config import load_stocks_config
            cfg = load_stocks_config()
        except Exception:
            cfg = {}

    features_dir = Path(cfg.get("output_dir", str(_REPO_ROOT / "stocks" / "outputs"))) / "features"

    df = _load_features(symbol, features_dir)

    if df is None or df.empty:
        return {
            "symbol": symbol,
            "status": "no_data",
            "note": f"No feature data available for {symbol}.",
        }

    # ---- Price ----
    price = float(df["close"].dropna().iloc[-1]) if "close" in df.columns else None

    # ---- 52-week range percentile ----
    range_pct = _price_range_percentile(df)

    # ---- Price vs SMA-200 ----
    sma200_pct = _price_vs_sma200(df)

    # ---- RSI ----
    rsi_val: Optional[float] = None
    if "rsi" in df.columns:
        rsi_series = df["rsi"].dropna()
        if not rsi_series.empty:
            rsi_val = float(rsi_series.iloc[-1])
    rsi_lbl = _rsi_label(rsi_val)

    # ---- ATR ----
    atr_val: Optional[float] = None
    atr_pct: Optional[float] = None
    if "atr" in df.columns:
        atr_series = df["atr"].dropna()
        if not atr_series.empty:
            atr_val = float(atr_series.iloc[-1])
            if price and price > 0:
                atr_pct = round(atr_val / price * 100, 2)

    # ---- Regime ----
    regime = "UNKNOWN"
    try:
        from stocks.models.predict_xgboost import detect_regime
        regime = detect_regime(df)
    except Exception as exc:
        logger.debug("score_entry regime detection failed for %s: %s", symbol, exc)

    # ---- Strategy agreement ----
    strategy_agreement = _get_strategy_agreement(symbol)
    consensus = strategy_agreement.pop("consensus")

    # ---- Data freshness ----
    last_date: Optional[str] = None
    if "date" in df.columns:
        last_date = str(df["date"].dropna().iloc[-1].date()) if not df["date"].dropna().empty else None

    note = _build_note(
        symbol=symbol,
        price=price or 0.0,
        range_pct=range_pct,
        rsi=rsi_val,
        rsi_lbl=rsi_lbl,
        regime=regime,
        strategy_agreement={**strategy_agreement, "consensus": consensus},
        atr_pct=atr_pct,
    )

    return {
        "symbol": symbol,
        "price": round(price, 2) if price is not None else None,
        "price_52w_range_pct": range_pct,
        "price_vs_sma200_pct": sma200_pct,
        "rsi_14": round(rsi_val, 1) if rsi_val is not None else None,
        "rsi_label": rsi_lbl,
        "atr_14": round(atr_val, 2) if atr_val is not None else None,
        "atr_pct_of_price": atr_pct,
        "regime": regime,
        "strategy_agreement": {**strategy_agreement, "consensus": consensus},
        "consensus": consensus,
        "note": note,
        "data_freshness": last_date,
    }
