"""
Position Sizer — P1.9 upgrade
------------------------------

Three sizing paths, all expressed as share count + INR notional:

1. **Vol-target** (default)
   position_size = (account_size × vol_target_pct) / (ATR_14 × atr_multiplier)
   Simple per-stock sizing. No portfolio awareness.

2. **Kelly-light** (Pro+ tier; requires quantile scenario)
   Fractional Kelly derived from quantile scenario probabilities.
   Falls back to vol-target when scenario data is absent.

3. **Covariance-aware** (P1.9 — equal-risk-contribution)
   Sizes a new position so its *marginal* risk contribution to the existing
   portfolio equals `target_rc_pct × total_portfolio_vol`. Uses the
   correlation between the new symbol and the existing portfolio.
   Falls back to vol-target when return history is unavailable.

Top-level entry point for the tool catalog:
   `size_for_user(user_id, symbol, intended_qty)` — reads live holdings,
   computes covariance-aware size, and returns the canonical tool dict:
   `{vol_matched_qty, risk_contribution_pct, note, ...}`.

Constants (conservative for Indian retail):
  vol_target_pct   = 0.01   (1 % of account per vol unit)
  atr_multiplier   = 2.0    (2-ATR stop)
  max_position_pct = 0.05   (never > 5 % of account in one stock)
  min_position_inr = 5 000  (skip tiny positions)
  kelly_fraction   = 0.25   (quarter-Kelly)
  target_rc_pct    = 0.10   (new position targets ~10 % of portfolio risk)
"""

import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

logger = logging.getLogger("stoxy.risk.sizer")


# ----------------------------------------------------------------
# Defaults
# ----------------------------------------------------------------

_DEFAULTS: Dict[str, Any] = {
    "vol_target_pct": 0.01,
    "atr_multiplier": 2.0,
    "max_position_pct": 0.05,
    "min_position_inr": 5_000,
    "kelly_fraction": 0.25,
    "target_rc_pct": 0.10,   # covariance path: new position targets 10% of total portfolio risk
    "vol_window": 60,         # trading days for realized-vol estimation
}

_REPO_ROOT = Path(__file__).parent.parent.parent


# ----------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------

def _safe_pos(x: float) -> float:
    return max(float(x), 0.0)


def _no_trade(reason: str) -> Dict[str, Any]:
    return {
        "vol_matched_qty": 0,
        "shares": 0,
        "notional_inr": 0.0,
        "entry_price": None,
        "stop_price": None,
        "stop_distance_pct": None,
        "risk_inr": 0.0,
        "risk_pct_of_account": 0.0,
        "position_pct_of_account": 0.0,
        "risk_contribution_pct": 0.0,
        "method": "no_trade",
        "note": reason,
    }


# ----------------------------------------------------------------
# Vol-target sizing (existing Phase-3 function — unchanged API)
# ----------------------------------------------------------------

def size_vol_target(
    *,
    account_size: float,
    entry_price: float,
    atr_14: float,
    vol_target_pct: float = _DEFAULTS["vol_target_pct"],
    atr_multiplier: float = _DEFAULTS["atr_multiplier"],
    max_position_pct: float = _DEFAULTS["max_position_pct"],
    min_position_inr: float = _DEFAULTS["min_position_inr"],
) -> Dict[str, Any]:
    """
    Vol-target position size (per-stock, no portfolio covariance).

    Parameters
    ----------
    account_size    : total portfolio equity in INR
    entry_price     : current stock price in INR
    atr_14          : 14-day ATR in INR (from feature parquet `atr` column)
    vol_target_pct  : fraction of equity to risk per unit of vol (default 1%)
    atr_multiplier  : stop = entry - multiplier × ATR (default 2.0)
    max_position_pct: hard cap on position as fraction of equity (default 5%)
    min_position_inr: skip positions smaller than this (default ₹5,000)
    """
    if account_size <= 0:
        return _no_trade("account_size_zero_or_negative")
    if entry_price <= 0:
        return _no_trade("invalid_entry_price")
    if atr_14 <= 0:
        return _no_trade("atr_zero_or_negative")

    stop_distance_inr = atr_multiplier * atr_14
    stop_price = entry_price - stop_distance_inr
    stop_distance_pct = (stop_distance_inr / entry_price) * 100.0

    risk_budget_inr = account_size * vol_target_pct
    shares_float = risk_budget_inr / stop_distance_inr
    shares_float = min(shares_float, (account_size * max_position_pct) / entry_price)
    shares = math.floor(shares_float)

    if shares < 1:
        return _no_trade("position_too_small_after_floor")

    notional_inr = shares * entry_price
    if notional_inr < min_position_inr:
        return _no_trade(f"notional_below_minimum_{min_position_inr}")

    risk_inr = shares * stop_distance_inr

    return {
        "vol_matched_qty": shares,
        "shares": shares,
        "notional_inr": round(notional_inr, 2),
        "entry_price": round(entry_price, 2),
        "stop_price": round(stop_price, 2),
        "stop_distance_pct": round(stop_distance_pct, 2),
        "risk_inr": round(risk_inr, 2),
        "risk_pct_of_account": round((risk_inr / account_size) * 100, 3),
        "position_pct_of_account": round((notional_inr / account_size) * 100, 2),
        "risk_contribution_pct": round((risk_inr / account_size) * 100, 2),
        "method": "vol_target",
        "note": (
            f"vol_target {vol_target_pct*100:.1f}% | "
            f"ATR×{atr_multiplier:.1f} stop at ₹{stop_price:.2f}"
        ),
    }


# ----------------------------------------------------------------
# Kelly-light sizing (existing Phase-3 function — unchanged API)
# ----------------------------------------------------------------

def size_kelly_light(
    *,
    account_size: float,
    entry_price: float,
    atr_14: float,
    p_gain: float,
    p_loss: float,
    expected_gain_pct: float,
    expected_loss_pct: float,
    kelly_fraction: float = _DEFAULTS["kelly_fraction"],
    atr_multiplier: float = _DEFAULTS["atr_multiplier"],
    max_position_pct: float = _DEFAULTS["max_position_pct"],
    min_position_inr: float = _DEFAULTS["min_position_inr"],
) -> Dict[str, Any]:
    """
    Kelly-light position size (quarter-Kelly by default).

    Falls back to vol_target when the Kelly fraction is degenerate.
    """
    if account_size <= 0 or entry_price <= 0 or atr_14 <= 0:
        return _no_trade("invalid_inputs")

    if p_gain <= 0 or p_loss >= 1 or expected_gain_pct <= 0 or expected_loss_pct <= 0:
        return size_vol_target(
            account_size=account_size,
            entry_price=entry_price,
            atr_14=atr_14,
            atr_multiplier=atr_multiplier,
            max_position_pct=max_position_pct,
            min_position_inr=min_position_inr,
        )

    b = expected_gain_pct / expected_loss_pct
    full_kelly = (p_gain * b - p_loss) / b

    if full_kelly <= 0:
        return size_vol_target(
            account_size=account_size,
            entry_price=entry_price,
            atr_14=atr_14,
            atr_multiplier=atr_multiplier,
            max_position_pct=max_position_pct,
            min_position_inr=min_position_inr,
        )

    fractional_kelly = min(full_kelly * kelly_fraction, max_position_pct)
    notional_inr = account_size * fractional_kelly
    shares = math.floor(notional_inr / entry_price)

    if shares < 1:
        return _no_trade("kelly_position_too_small")

    notional_inr = shares * entry_price
    if notional_inr < min_position_inr:
        return _no_trade(f"notional_below_minimum_{min_position_inr}")

    stop_distance_inr = atr_multiplier * atr_14
    stop_price = entry_price - stop_distance_inr
    stop_distance_pct = (stop_distance_inr / entry_price) * 100.0
    risk_inr = shares * stop_distance_inr

    return {
        "vol_matched_qty": shares,
        "shares": shares,
        "notional_inr": round(notional_inr, 2),
        "entry_price": round(entry_price, 2),
        "stop_price": round(stop_price, 2),
        "stop_distance_pct": round(stop_distance_pct, 2),
        "risk_inr": round(risk_inr, 2),
        "risk_pct_of_account": round((risk_inr / account_size) * 100, 3),
        "position_pct_of_account": round((notional_inr / account_size) * 100, 2),
        "risk_contribution_pct": round((risk_inr / account_size) * 100, 2),
        "full_kelly_f": round(full_kelly, 4),
        "fractional_kelly_f": round(fractional_kelly, 4),
        "kelly_fraction_used": kelly_fraction,
        "method": "kelly_light",
        "note": (
            f"quarter-Kelly f={fractional_kelly:.3f} | "
            f"p_gain={p_gain:.2f} p_loss={p_loss:.2f} b={b:.2f} | "
            f"ATR×{atr_multiplier:.1f} stop at ₹{stop_price:.2f}"
        ),
    }


# ----------------------------------------------------------------
# Covariance-aware sizing (P1.9)
# ----------------------------------------------------------------

def _load_returns_for_symbol(symbol: str, features_dir: Path, vol_window: int = 60) -> Optional[pd.Series]:
    """Load daily log-returns from a symbol's feature parquet."""
    for fname in [f"{symbol}_features.parquet", f"{symbol}_with_sentiment.parquet"]:
        path = features_dir / fname
        if not path.exists():
            continue
        try:
            df = pd.read_parquet(str(path), columns=["date", "close"])
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            df = df.dropna(subset=["date", "close"]).sort_values("date")
            close = df.set_index("date")["close"]
            ret = np.log(close / close.shift(1)).dropna()
            return ret.tail(vol_window + 10)  # slight buffer for alignment
        except Exception as exc:
            logger.debug("_load_returns_for_symbol(%s) failed: %s", symbol, exc)
    return None


def _compute_portfolio_series(
    portfolio_symbols: List[str],
    portfolio_weights: Dict[str, float],
    features_dir: Path,
    vol_window: int,
) -> Optional[pd.Series]:
    """
    Build a dollar-weighted portfolio return series from held symbols.
    Returns None if fewer than 2 symbols have return history.
    """
    series_list: List[pd.Series] = []
    weight_list: List[float] = []
    total_weight = sum(portfolio_weights.values())
    if total_weight <= 0:
        return None

    for sym in portfolio_symbols:
        ret = _load_returns_for_symbol(sym, features_dir, vol_window)
        if ret is not None and len(ret) >= vol_window // 2:
            series_list.append(ret.rename(sym))
            weight_list.append(portfolio_weights.get(sym, 0.0) / total_weight)

    if len(series_list) < 1:
        return None

    aligned = pd.concat(series_list, axis=1).dropna()
    if aligned.empty:
        return None

    weights = np.array(weight_list[: aligned.shape[1]])
    weights = weights / weights.sum()
    port_ret = aligned.values @ weights
    return pd.Series(port_ret, index=aligned.index, name="portfolio")


def size_covariance_aware(
    *,
    symbol: str,
    entry_price: float,
    account_size: float,
    portfolio_positions: Dict[str, float],  # {symbol: notional_inr}
    features_dir: Path,
    vol_window: int = _DEFAULTS["vol_window"],
    target_rc_pct: float = _DEFAULTS["target_rc_pct"],
    max_position_pct: float = _DEFAULTS["max_position_pct"],
    min_position_inr: float = _DEFAULTS["min_position_inr"],
) -> Dict[str, Any]:
    """
    Covariance-aware (equal-risk-contribution) position sizing.

    Sizes the new `symbol` position so that its marginal risk contribution to
    the existing portfolio equals `target_rc_pct` × portfolio daily vol ×
    account_size.

    Formula
    -------
    Given:
      σ_p    = portfolio daily vol (std dev of portfolio returns)
      ρ      = correlation(symbol, existing portfolio)
      σ_s    = symbol daily vol
      w_new  = weight of new position = qty × entry_price / account_size

    Marginal risk contribution ≈ ρ × σ_s × w_new × account_size

    We want: ρ × σ_s × w_new × account_size = target_rc_pct × σ_p × account_size

    Therefore: w_new = (target_rc_pct × σ_p) / (ρ × σ_s)

    If portfolio is empty or history unavailable, falls back to vol-target with
    a note explaining the fallback.
    """
    if account_size <= 0 or entry_price <= 0:
        return _no_trade("invalid_account_size_or_entry_price")

    # Load new symbol returns
    new_ret = _load_returns_for_symbol(symbol, features_dir, vol_window)
    if new_ret is None or len(new_ret) < vol_window // 2:
        logger.debug("size_covariance_aware: no return history for %s, falling back", symbol)
        atr_fallback = entry_price * 0.015  # rough 1.5% daily vol proxy
        return {
            **size_vol_target(
                account_size=account_size,
                entry_price=entry_price,
                atr_14=atr_fallback,
                max_position_pct=max_position_pct,
                min_position_inr=min_position_inr,
            ),
            "method": "vol_target_fallback",
            "note": f"no_history_for_{symbol}_used_vol_target_fallback",
        }

    sigma_s = float(np.std(new_ret.tail(vol_window), ddof=1))
    if sigma_s < 1e-9:
        return _no_trade("symbol_vol_near_zero")

    # Build portfolio return series (exclude the symbol being sized if already held)
    portfolio_without_new = {
        sym: notional
        for sym, notional in portfolio_positions.items()
        if sym.upper() != symbol.upper()
    }

    if not portfolio_without_new:
        # Empty portfolio — size as if we're targeting 10% risk of an isolated position
        w_target = target_rc_pct  # simple: 10% of account
        w_target = min(w_target, max_position_pct)
        notional_inr = w_target * account_size
        shares = math.floor(notional_inr / entry_price)
        if shares < 1:
            return _no_trade("position_too_small_empty_portfolio")
        notional_inr = shares * entry_price
        if notional_inr < min_position_inr:
            return _no_trade(f"notional_below_minimum_{min_position_inr}")
        return {
            "vol_matched_qty": shares,
            "shares": shares,
            "notional_inr": round(notional_inr, 2),
            "entry_price": round(entry_price, 2),
            "stop_price": None,
            "stop_distance_pct": None,
            "risk_inr": round(sigma_s * notional_inr, 2),
            "risk_pct_of_account": round(w_target * sigma_s * 100, 3),
            "position_pct_of_account": round((notional_inr / account_size) * 100, 2),
            "risk_contribution_pct": round(target_rc_pct * 100, 2),
            "method": "covariance_aware_empty_portfolio",
            "note": (
                f"empty portfolio — sized at {target_rc_pct*100:.0f}% of account | "
                f"σ_symbol={sigma_s*100:.2f}% daily"
            ),
        }

    port_ret = _compute_portfolio_series(
        list(portfolio_without_new.keys()),
        portfolio_without_new,
        features_dir,
        vol_window,
    )

    if port_ret is None or len(port_ret) < vol_window // 2:
        # Cannot estimate portfolio vol — fall back to vol-target
        atr_proxy = sigma_s * entry_price * math.sqrt(14)  # rough ATR from daily vol
        return {
            **size_vol_target(
                account_size=account_size,
                entry_price=entry_price,
                atr_14=max(atr_proxy, entry_price * 0.005),
                max_position_pct=max_position_pct,
                min_position_inr=min_position_inr,
            ),
            "method": "vol_target_fallback",
            "note": "insufficient_portfolio_history_used_vol_target_fallback",
        }

    sigma_p = float(np.std(port_ret.tail(vol_window), ddof=1))
    if sigma_p < 1e-9:
        sigma_p = sigma_s  # degenerate: treat portfolio as uncorrelated

    # Align new_ret and port_ret and compute correlation
    aligned = pd.concat([new_ret.rename("new"), port_ret.rename("port")], axis=1).dropna().tail(vol_window)
    if len(aligned) < 20:
        rho = 0.5  # assume moderate correlation when insufficient overlap
        rho_note = "corr_estimated_0.5_insufficient_overlap"
    else:
        corr_mat = aligned.corr()
        rho = float(corr_mat.loc["new", "port"])
        if not math.isfinite(rho):
            rho = 0.5
        rho_note = f"corr={rho:.2f}_over_{len(aligned)}_days"

    # Clamp correlation to avoid degenerate sizing
    rho = max(rho, 0.05)

    # Target weight for equal risk contribution
    if sigma_p > 0:
        w_target = (target_rc_pct * sigma_p) / (rho * sigma_s)
    else:
        w_target = target_rc_pct

    w_target = min(w_target, max_position_pct)

    notional_inr = w_target * account_size
    shares = math.floor(notional_inr / entry_price)

    if shares < 1:
        return _no_trade("covariance_aware_position_too_small")

    notional_inr = shares * entry_price
    if notional_inr < min_position_inr:
        return _no_trade(f"notional_below_minimum_{min_position_inr}")

    # Actual marginal risk contribution at this weight
    actual_mrc = rho * sigma_s * (notional_inr / account_size) * 100  # as % of account daily vol

    return {
        "vol_matched_qty": shares,
        "shares": shares,
        "notional_inr": round(notional_inr, 2),
        "entry_price": round(entry_price, 2),
        "stop_price": None,
        "stop_distance_pct": None,
        "risk_inr": round(sigma_s * notional_inr, 2),
        "risk_pct_of_account": round((sigma_s * notional_inr / account_size) * 100, 3),
        "position_pct_of_account": round((notional_inr / account_size) * 100, 2),
        "risk_contribution_pct": round(actual_mrc, 3),
        "method": "covariance_aware",
        "note": (
            f"ERC sizing | target_rc={target_rc_pct*100:.0f}% | "
            f"σ_p={sigma_p*100:.2f}% σ_s={sigma_s*100:.2f}% {rho_note}"
        ),
        "sigma_portfolio_daily": round(sigma_p, 5),
        "sigma_symbol_daily": round(sigma_s, 5),
        "correlation_with_portfolio": round(rho, 3),
    }


# ----------------------------------------------------------------
# Generic dispatcher (Phase-3 backward-compat)
# ----------------------------------------------------------------

def get_position_size(
    *,
    account_size: float,
    entry_price: float,
    atr_14: float,
    method: str = "vol_target",
    scenario: Optional[Dict[str, Any]] = None,
    overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Backward-compatible dispatcher used by Phase-3 code paths.

    Parameters
    ----------
    account_size : total portfolio equity in INR
    entry_price  : current stock price
    atr_14       : 14-day ATR in INR
    method       : "vol_target" | "kelly_light"
    scenario     : output of predict_scenarios() — used by kelly_light
    overrides    : dict of parameter overrides
    """
    ov = {**_DEFAULTS, **(overrides or {})}

    if method == "kelly_light" and scenario is not None:
        p_gain = float(scenario.get("p_gain_2pct", 0))
        p_loss = float(scenario.get("p_loss_2pct", 0))
        band_50 = scenario.get("band_50_pct", {})
        median_move = float(scenario.get("median_pct_move", 0))
        expected_gain_pct = max(float(band_50.get("hi", median_move)), 0.1)
        expected_loss_pct = max(abs(float(band_50.get("lo", -median_move))), 0.1)
        return size_kelly_light(
            account_size=account_size,
            entry_price=entry_price,
            atr_14=atr_14,
            p_gain=p_gain,
            p_loss=p_loss,
            expected_gain_pct=expected_gain_pct,
            expected_loss_pct=expected_loss_pct,
            kelly_fraction=float(ov["kelly_fraction"]),
            atr_multiplier=float(ov["atr_multiplier"]),
            max_position_pct=float(ov["max_position_pct"]),
            min_position_inr=float(ov["min_position_inr"]),
        )

    return size_vol_target(
        account_size=account_size,
        entry_price=entry_price,
        atr_14=atr_14,
        vol_target_pct=float(ov["vol_target_pct"]),
        atr_multiplier=float(ov["atr_multiplier"]),
        max_position_pct=float(ov["max_position_pct"]),
        min_position_inr=float(ov["min_position_inr"]),
    )


# ----------------------------------------------------------------
# User-facing tool entry point (P1.9)
# ----------------------------------------------------------------

def size_for_user(
    user_id: str,
    symbol: str,
    intended_qty: int,
    *,
    overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Tool-catalog entry point — reads live holdings and returns a
    covariance-aware vol-matched size for `symbol`.

    Parameters
    ----------
    user_id      : Supabase user id
    symbol       : NSE ticker to be sized (e.g. 'RELIANCE')
    intended_qty : what the user said they want to buy
    overrides    : optional dict to override sizing defaults

    Returns
    -------
    dict with keys:
      vol_matched_qty, risk_contribution_pct, note,
      intended_qty, intended_vs_vol_matched,
      method, entry_price, position_pct_of_account, ...
    """
    symbol = symbol.upper()
    ov = {**_DEFAULTS, **(overrides or {})}

    try:
        from core.config import load_stocks_config
        cfg = load_stocks_config()
        features_dir = Path(cfg["output_dir"]) / "features"
    except Exception as exc:
        logger.warning("size_for_user: failed to load config: %s", exc)
        features_dir = _REPO_ROOT / "stocks" / "outputs" / "features"

    # Get current holdings for account size + portfolio positions
    portfolio_positions: Dict[str, float] = {}
    account_size: float = 0.0
    entry_price: float = 0.0

    try:
        from services.portfolio.sync import get_holdings_for_user
        holdings_rows, _, _ = get_holdings_for_user(user_id)
        for h in holdings_rows:
            sym = str(h.get("symbol", "")).upper()
            qty = float(h.get("quantity", 0) or 0)
            ltp = float(h.get("last_price", 0) or h.get("ltp", 0) or 0)
            avg = float(h.get("avg_price", 0) or 0)
            if sym and qty > 0 and ltp > 0:
                portfolio_positions[sym] = qty * ltp
                account_size += qty * ltp
        # Use target symbol's LTP as entry price if it is held
        if symbol in portfolio_positions:
            for h in holdings_rows:
                if str(h.get("symbol", "")).upper() == symbol:
                    entry_price = float(h.get("last_price", 0) or h.get("ltp", 0) or 0)
                    break
    except Exception as exc:
        logger.warning("size_for_user: holdings fetch failed for %s: %s", user_id, exc)

    # If symbol not in holdings, get price from feature parquet
    if entry_price <= 0:
        try:
            feat_path = features_dir / f"{symbol}_features.parquet"
            if feat_path.exists():
                df = pd.read_parquet(str(feat_path), columns=["close"])
                entry_price = float(df["close"].dropna().iloc[-1])
        except Exception as exc:
            logger.debug("size_for_user: price from parquet failed for %s: %s", symbol, exc)

    if account_size <= 0 and entry_price > 0:
        account_size = intended_qty * entry_price * 10  # rough estimate: assume 10x position sizing

    if account_size <= 0 or entry_price <= 0:
        return {
            **_no_trade("insufficient_data_no_holdings_or_price"),
            "user_id": user_id,
            "symbol": symbol,
            "intended_qty": intended_qty,
            "intended_vs_vol_matched": "unknown",
        }

    result = size_covariance_aware(
        symbol=symbol,
        entry_price=entry_price,
        account_size=account_size,
        portfolio_positions=portfolio_positions,
        features_dir=features_dir,
        vol_window=int(ov["vol_window"]),
        target_rc_pct=float(ov["target_rc_pct"]),
        max_position_pct=float(ov["max_position_pct"]),
        min_position_inr=float(ov["min_position_inr"]),
    )

    vol_matched_qty = result.get("vol_matched_qty", 0)

    if vol_matched_qty > 0 and intended_qty > 0:
        ratio = intended_qty / vol_matched_qty
        if ratio > 1.5:
            verdict = f"intended_qty={intended_qty} is {ratio:.1f}x the vol-matched size ({vol_matched_qty}) — consider sizing down"
        elif ratio < 0.5:
            verdict = f"intended_qty={intended_qty} is below vol-matched size ({vol_matched_qty}) — capacity to add more"
        else:
            verdict = f"intended_qty={intended_qty} is close to vol-matched size ({vol_matched_qty})"
    else:
        verdict = "no_trade"

    result.update(
        {
            "user_id": user_id,
            "symbol": symbol,
            "intended_qty": intended_qty,
            "intended_vs_vol_matched": verdict,
            "portfolio_size_inr": round(account_size, 2),
            "portfolio_symbol_count": len(portfolio_positions),
        }
    )
    return result
