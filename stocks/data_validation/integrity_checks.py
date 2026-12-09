# stocks/data_validation/integrity_checks.py
"""
Pure data-integrity detection. No I/O side effects — callers pass DataFrames.
Classifies price discontinuities (real split vs corruption), impossible index
moves, staleness, and sanity violations. See
docs/superpowers/specs/2026-06-15-data-integrity-job-design.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable, Optional

import numpy as np
import pandas as pd


@dataclass
class Anomaly:
    symbol: str
    kind: str          # real_split | unbacked_discontinuity | impossible_move | stale | sanity
    date: Optional[str]
    severity: str      # critical | warn
    detail: str
    suggested_action: str  # currently always "refetch"; "review"/"ok_adjusted" reserved for future use


def resolve_asset_class(symbol: str, cfg: dict) -> str:
    index_symbols = {s.upper() for s in cfg.get("data_quality", {}).get("index_symbols", [])}
    return "index" if symbol.upper() in index_symbols else "stock"


def _norm(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [c.lower() for c in out.columns]
    if "date" in out.columns:
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
        out = out.sort_values("date").reset_index(drop=True)
    return out


def detect_discontinuities(
    df: pd.DataFrame,
    corp_actions: Optional[pd.DataFrame],
    *,
    symbol: str,
    asset_class: str,
    threshold_pct: float,
    match_window: int,
    signflip_pct: float = 0.40,
    signflip_window: int = 5,
) -> list[Anomaly]:
    d = _norm(df)
    if "close" not in d.columns or len(d) < 2:
        return []
    closes = d["close"].astype(float)
    ret = closes.pct_change()
    anomalies: list[Anomaly] = []

    # finite filter: a zero prior close yields inf pct_change; that row is caught
    # by detect_sanity (non-positive price), so exclude it here to avoid "inf%" tickets.
    big_idx = ret.index[(ret.abs() > threshold_pct) & np.isfinite(ret)]

    if asset_class == "index":
        for idx in big_idx:
            dt = d["date"].iloc[idx] if "date" in d.columns else None
            anomalies.append(Anomaly(
                symbol, "impossible_move", str(dt)[:10] if dt is not None else None,
                "critical",
                f"{ret.iloc[idx]*100:+.1f}% single-day move ({closes.iloc[idx-1]:.2f}->{closes.iloc[idx]:.2f}); indices cannot move this much",
                "refetch",
            ))
        # sign-flip cluster: >=2 moves > signflip_pct of opposite sign within window
        flips = ret.index[(ret.abs() > signflip_pct) & np.isfinite(ret)]
        for i in range(len(flips)):
            for j in range(i + 1, len(flips)):
                if flips[j] - flips[i] > signflip_window:
                    break
                if ret.iloc[flips[i]] * ret.iloc[flips[j]] < 0:
                    dt = d["date"].iloc[flips[j]] if "date" in d.columns else None
                    anomalies.append(Anomaly(
                        symbol, "impossible_move", str(dt)[:10] if dt is not None else None,
                        "critical",
                        f"sign-flipping moves {ret.iloc[flips[i]]*100:+.0f}% then {ret.iloc[flips[j]]*100:+.0f}% within {signflip_window} sessions (corruption fingerprint)",
                        "refetch",
                    ))
                    break
        # de-dup by (date, kind)
        seen, uniq = set(), []
        for a in anomalies:
            key = (a.date, a.kind)
            if key not in seen:
                seen.add(key); uniq.append(a)
        return uniq

    # stock asset class — cross-check corp actions
    ca = None
    if corp_actions is not None and not corp_actions.empty:
        ca = corp_actions.copy()
        ca.columns = [c.lower() for c in ca.columns]
        if "date" in ca.columns:
            ca["date"] = pd.to_datetime(ca["date"], errors="coerce")
        if "ratio" in ca.columns:
            ca["ratio"] = pd.to_numeric(ca["ratio"], errors="coerce")

    for idx in big_idx:
        dt = d["date"].iloc[idx] if "date" in d.columns else None
        move_ratio = closes.iloc[idx - 1] / closes.iloc[idx] if closes.iloc[idx] else float("inf")
        matched = False
        if ca is not None and "date" in ca.columns and "ratio" in ca.columns and dt is not None:
            window = pd.Timedelta(days=match_window * 2)  # calendar slack ~ trading window
            near = ca[(ca["date"] >= dt - window) & (ca["date"] <= dt + window)]
            for r in near["ratio"].dropna():
                if r > 0 and abs(move_ratio / r - 1.0) < 0.10:  # within 10% of a recorded ratio
                    matched = True
                    break
        if matched:
            anomalies.append(Anomaly(
                symbol, "real_split", str(dt)[:10] if dt is not None else None, "warn",
                f"{ret.iloc[idx]*100:+.1f}% move matches recorded corp-action ratio ~{move_ratio:.2f}; residual jump => not cleanly adjusted",
                "refetch",
            ))
        else:
            anomalies.append(Anomaly(
                symbol, "unbacked_discontinuity", str(dt)[:10] if dt is not None else None, "critical",
                f"{ret.iloc[idx]*100:+.1f}% move ({closes.iloc[idx-1]:.2f}->{closes.iloc[idx]:.2f}) with no matching corp-action — corrupt/unadjusted",
                "refetch",
            ))
    return anomalies


def detect_staleness(
    df: pd.DataFrame,
    *,
    nse_today: date,
    max_lag_trading_days: int,
    trading_days_between: Optional[Callable[[date, date], list]] = None,
) -> Optional[Anomaly]:
    d = _norm(df)
    if "date" not in d.columns or d.empty:
        return None
    last_dt = d["date"].max()
    if pd.isna(last_dt):
        return None
    last_d = last_dt.date()
    sym = str(d["ticker"].iloc[0]) if "ticker" in d.columns else "?"
    # A row dated after "today" is itself corruption (bad timestamp/timezone) — flag it.
    if last_d > nse_today:
        return Anomaly(
            symbol=sym, kind="stale", date=str(last_d), severity="critical",
            detail=f"last_date {last_d} is in the future relative to {nse_today} (corrupt timestamp)",
            suggested_action="refetch",
        )
    if trading_days_between is None:
        from core.trading_calendar import get_trading_days_between
        trading_days_between = get_trading_days_between
    sessions_after = [x for x in trading_days_between(last_d, nse_today) if x > last_d]
    if len(sessions_after) > max_lag_trading_days:
        return Anomaly(
            symbol=sym, kind="stale", date=str(last_d), severity="critical",
            detail=f"last_date {last_d} is {len(sessions_after)} trading sessions behind {nse_today} (max {max_lag_trading_days})",
            suggested_action="refetch",
        )
    return None


def detect_sanity(df: pd.DataFrame) -> list[Anomaly]:
    d = _norm(df)
    out: list[Anomaly] = []
    sym = str(d["ticker"].iloc[0]) if "ticker" in d.columns and len(d) else "?"
    for col in ("open", "high", "low", "close"):
        if col in d.columns and (pd.to_numeric(d[col], errors="coerce") <= 0).any():
            out.append(Anomaly(sym, "sanity", None, "critical", f"{col} has non-positive values", "refetch"))
    if {"high", "low"}.issubset(d.columns) and (pd.to_numeric(d["high"], errors="coerce") < pd.to_numeric(d["low"], errors="coerce")).any():
        out.append(Anomaly(sym, "sanity", None, "critical", "high<low rows present", "refetch"))
    if "date" in d.columns and d["date"].duplicated().any():
        out.append(Anomaly(sym, "sanity", None, "warn", "duplicate dates present", "refetch"))
    return out


def scan_symbol(
    symbol: str,
    df: pd.DataFrame,
    corp_actions: Optional[pd.DataFrame],
    *,
    asset_class: str,
    nse_today: date,
    cfg: dict,
) -> list[Anomaly]:
    dq = cfg.get("data_quality", {})
    thr = dq.get("integrity_index_move_pct", 0.20) if asset_class == "index" else dq.get("integrity_stock_move_pct", 0.25)
    out = detect_discontinuities(
        df, corp_actions, symbol=symbol, asset_class=asset_class,
        threshold_pct=thr, match_window=dq.get("corp_action_match_window", 5),
        signflip_pct=dq.get("integrity_signflip_pct", 0.40),
        signflip_window=dq.get("integrity_signflip_window", 5),
    )
    stale = detect_staleness(df, nse_today=nse_today,
                             max_lag_trading_days=dq.get("integrity_staleness_trading_days", 2))
    if stale:
        stale.symbol = symbol
        out.append(stale)
    out.extend(Anomaly(symbol, a.kind, a.date, a.severity, a.detail, a.suggested_action) for a in detect_sanity(df))

    # Filter out anomalies that match the known_events whitelist in config.
    # Use this for genuine market crash events (e.g. Hindenburg, COVID bounce)
    # that exceed the discontinuity threshold but are not data errors.
    known = dq.get("known_events", [])
    if known:
        exempt = {(e["symbol"], e["date"]) for e in known if "symbol" in e and "date" in e}
        out = [a for a in out if (symbol, a.date) not in exempt]

    return out
