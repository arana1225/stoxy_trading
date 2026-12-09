"""
Stoxy Risk & Sizing API
------------------------

GET  /risk/size/{symbol}
    Vol-target or Kelly-light position sizing for a single stock.
    Query params:
      account_size  (required)  total portfolio equity in INR
      method        (optional)  "vol_target" (default) | "kelly_light"
      horizon       (optional)  horizon for Kelly scenario (default 5)
      vol_target_pct  (optional) override 1% default
      atr_multiplier  (optional) override 2.0 default
      max_position_pct (optional) override 5% cap
      kelly_fraction  (optional) override 0.25 default

POST /risk/portfolio
    Factor decomposition for a portfolio.
    Body: {"positions": {"RELIANCE": 50000, "TCS": 30000, ...}}
"""

import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from core.config import load_stocks_config
from services.risk.position_sizer import get_position_size
from services.risk.portfolio_decomposer import decompose_portfolio
from stocks.models.predict_quantile import predict_scenarios

router = APIRouter(prefix="/risk", tags=["risk"])

_VALID_HORIZONS = {1, 5, 21, 63}
_VALID_METHODS = {"vol_target", "kelly_light"}


def _get_atr(symbol: str, cfg: Dict[str, Any]) -> Optional[float]:
    """Read the most recent ATR-14 value from the feature parquet."""
    import pandas as pd
    features_dir = os.path.join(cfg["output_dir"], "features")
    for fname in [f"{symbol}_with_sentiment.parquet", f"{symbol}_features.parquet"]:
        path = os.path.join(features_dir, fname)
        if os.path.exists(path):
            try:
                df = pd.read_parquet(path, columns=[cfg["date_column"], "close", "atr"])
                df = df.dropna(subset=["atr"]).sort_values(cfg["date_column"])
                if df.empty:
                    return None
                last = df.iloc[-1]
                return float(last["atr"]), float(last["close"])
            except Exception:
                pass
    return None


@router.get("/size/{symbol}")
def get_size(
    symbol: str,
    account_size: float = Query(..., description="Total portfolio equity in INR"),
    method: str = Query(default="vol_target", description="'vol_target' or 'kelly_light'"),
    horizon: int = Query(default=5, description="Horizon for Kelly scenario (1/5/21/63)"),
    vol_target_pct: Optional[float] = Query(default=None, description="Override vol target (e.g. 0.01)"),
    atr_multiplier: Optional[float] = Query(default=None, description="Override ATR stop multiplier (e.g. 2.0)"),
    max_position_pct: Optional[float] = Query(default=None, description="Override max position cap (e.g. 0.05)"),
    kelly_fraction: Optional[float] = Query(default=None, description="Override Kelly fraction (e.g. 0.25)"),
):
    """
    Position size for a single stock.

    Returns shares, notional INR, stop price, risk INR, and method used.
    For Kelly-light, also returns full_kelly_f and fractional_kelly_f.
    """
    symbol = symbol.upper().strip()

    if method not in _VALID_METHODS:
        raise HTTPException(status_code=400,
                            detail=f"Invalid method '{method}'. Valid: {sorted(_VALID_METHODS)}")
    if account_size <= 0:
        raise HTTPException(status_code=400, detail="account_size must be > 0")
    if horizon not in _VALID_HORIZONS:
        raise HTTPException(status_code=400,
                            detail=f"Invalid horizon {horizon}. Valid: {sorted(_VALID_HORIZONS)}")

    try:
        cfg = load_stocks_config()
        result = _get_atr(symbol, cfg)
        if result is None:
            raise HTTPException(status_code=404,
                                detail=f"No feature data found for {symbol}")
        atr_14, entry_price = result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    overrides: Dict[str, Any] = {}
    if vol_target_pct is not None:
        overrides["vol_target_pct"] = vol_target_pct
    if atr_multiplier is not None:
        overrides["atr_multiplier"] = atr_multiplier
    if max_position_pct is not None:
        overrides["max_position_pct"] = max_position_pct
    if kelly_fraction is not None:
        overrides["kelly_fraction"] = kelly_fraction

    scenario = None
    if method == "kelly_light":
        try:
            scenario = predict_scenarios(symbol, horizon, cfg=cfg)
            if "error" in scenario and len(scenario) <= 4:
                scenario = None   # no quantile models yet — fall back to vol_target
        except Exception:
            scenario = None

    sizing = get_position_size(
        account_size=account_size,
        entry_price=entry_price,
        atr_14=atr_14,
        method=method,
        scenario=scenario,
        overrides=overrides,
    )

    return {
        "symbol": symbol,
        "account_size": account_size,
        "current_price": round(entry_price, 2),
        "atr_14": round(atr_14, 4),
        **sizing,
        "scenario_used": scenario is not None,
        "horizon": horizon if method == "kelly_light" else None,
    }


class PortfolioRequest(BaseModel):
    positions: Dict[str, float]


@router.post("/portfolio")
def portfolio_decompose(body: PortfolioRequest):
    """
    Risk decomposition for a portfolio of NSE stocks.

    Input: {"positions": {"RELIANCE": 50000, "TCS": 30000}}
    Values are notional INR for each position.

    Returns:
      - Per-symbol: weight, sector, beta (60d vs universe proxy), daily vol
      - Sector exposure breakdown
      - Concentration warnings (stock >10%, sector >30%, top-5 >60%)
      - Portfolio metrics: weighted beta, portfolio daily vol, 95% 1-day VaR
    """
    if not body.positions:
        raise HTTPException(status_code=400, detail="positions dict is empty")
    if len(body.positions) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 positions per request")
    for sym, notional in body.positions.items():
        if notional < 0:
            raise HTTPException(status_code=400,
                                detail=f"Notional for {sym} must be >= 0")

    # Filter zero positions
    positions = {s.upper(): v for s, v in body.positions.items() if v > 0}
    if not positions:
        raise HTTPException(status_code=400, detail="All positions have zero notional")

    try:
        cfg = load_stocks_config()
        result = decompose_portfolio(positions, cfg=cfg)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    return result
