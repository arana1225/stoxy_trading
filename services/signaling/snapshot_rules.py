"""
Stock Snapshot classifier — Tailwinds / Headwinds.

Pure, LLM-free rules. Each rule maps one data point from the digest / strategy
signals / factor scores / ML prediction into a SnapshotFact, or returns None to
omit it silently (never fabricate, never emit a "no data" placeholder).

Four hard lines (see spec 2026-06-12):
  1. No aggregate verdict — the favor/against split IS the output.
  2. Both columns always available — caller renders both.
  3. Facts, not directives — no buy/sell/should language in any template.
  4. No fabrication — a factor with no data returns None.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date as _date
from typing import Any, Optional

logger = logging.getLogger("stoxy.signaling.snapshot")


@dataclass
class SnapshotFact:
    direction: str        # "favor" | "against" | "watch"
    factor: str           # momentum|value|quality|volatility|sentiment|price|insider|event|ml
    label: str            # short bold headline
    plain_english: str    # the fact + term explained, no buy/sell
    evidence: dict        # raw numbers behind it (audit / tooltip)
    source: str           # provenance, e.g. "NSE close", "strategy:nifty_momentum"
    freshness: str        # ISO date or human "today 4:00pm"

    def to_dict(self) -> dict:
        return {
            "direction": self.direction,
            "factor": self.factor,
            "label": self.label,
            "plain_english": self.plain_english,
            "evidence": self.evidence,
            "source": self.source,
            "freshness": self.freshness,
        }


@dataclass
class StockSnapshot:
    symbol: str
    as_of: str
    synced_at: str
    tailwinds: list = field(default_factory=list)   # SnapshotFact (favor)
    headwinds: list = field(default_factory=list)   # SnapshotFact (against)
    watch: list = field(default_factory=list)       # SnapshotFact (watch)
    synthesis: str = ""

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "as_of": self.as_of,
            "synced_at": self.synced_at,
            "tailwinds": [f.to_dict() for f in self.tailwinds],
            "headwinds": [f.to_dict() for f in self.headwinds],
            "watch": [f.to_dict() for f in self.watch],
            "synthesis": self.synthesis,
        }


def _find_signal(strategy_blocks: list, strategy: str, symbol: str) -> Optional[dict]:
    """Flatten get_all_strategy_signals output and return the signal dict for
    (strategy, symbol), or None."""
    sym = (symbol or "").upper()
    for block in strategy_blocks or []:
        if block.get("strategy") != strategy:
            continue
        for sig in block.get("signals", []) or []:
            if str(sig.get("symbol", "")).upper() == sym:
                return sig
    return None


_MOMENTUM_THRESHOLD_PCT = 10.0  # |12-month return| below this is "flat" → omit


def rule_momentum(strategy_blocks: list, symbol: str) -> Optional[SnapshotFact]:
    # Classify by the ACTUAL 12-month return, not the strategy's relative-rank
    # BUY/SELL. nifty_momentum can flag a stock that is down sharply as "BUY"
    # because it ranks top-decile among a falling universe — but to a user a
    # stock that is down 55% is a headwind, not a "strong run". The honest,
    # intuitive lens is the sign and size of the trailing return itself.
    sig = _find_signal(strategy_blocks, "nifty_momentum", symbol)
    if not sig:
        return None
    pct = _num(sig.get("raw_momentum_pct"))
    if pct is None:
        return None
    if pct >= _MOMENTUM_THRESHOLD_PCT:
        return SnapshotFact(
            "favor", "momentum", "Strong 12-month run",
            f"Up {pct:.0f}% over the past year — a sustained upward trend. (Momentum)",
            {"momentum_pct": pct}, "strategy:nifty_momentum", "latest close",
        )
    if pct <= -_MOMENTUM_THRESHOLD_PCT:
        return SnapshotFact(
            "against", "momentum", "Down over the past year",
            f"Down {abs(pct):.0f}% over the past year — a sustained downward trend. (Momentum)",
            {"momentum_pct": pct}, "strategy:nifty_momentum", "latest close",
        )
    return None


def _num(v) -> Optional[float]:
    try:
        if v is None:
            return None
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def rule_value(fundamentals: dict, anchors: dict) -> Optional[SnapshotFact]:
    pe = _num((fundamentals or {}).get("pe_ratio"))
    # Benchmark against SECTOR peers when available (B03 correction), else the
    # whole-universe median. "Cheap vs your own sector" is the honest read.
    sector_med = _num((anchors or {}).get("sector_pe_median"))
    med = sector_med if sector_med is not None and sector_med > 0 \
        else _num((anchors or {}).get("pe_median"))
    peer_word = "sector peers" if sector_med else "peer group"
    if pe is None or med is None or pe <= 0 or med <= 0:
        return None
    if pe < med * 0.95:
        return SnapshotFact(
            "favor", "value", "Reasonably priced",
            f"P/E of {pe:.0f} sits below its {peer_word} (~{med:.0f}) — you pay "
            f"less per ₹ of earnings than the average peer. (Value)",
            {"pe": pe, "pe_median": med}, "Screener.in", "latest filing",
        )
    if pe > med * 1.10:
        return SnapshotFact(
            "against", "value", "Pricier than its peers",
            f"P/E of {pe:.0f} sits above its {peer_word} (~{med:.0f}) — you pay "
            f"more per ₹ of earnings. (Value)",
            {"pe": pe, "pe_median": med}, "Screener.in", "latest filing",
        )
    return None


def rule_quality(fundamentals: dict, anchors: dict, is_bank: bool = False) -> Optional[SnapshotFact]:
    roe = _num((fundamentals or {}).get("roe"))
    # Prefer the sector ROE benchmark when present (B03), else the universe median.
    sector_roe_med = _num((anchors or {}).get("sector_roe_median"))
    roe_med = sector_roe_med if sector_roe_med is not None else _num((anchors or {}).get("roe_median"))

    # Banks are deposit-funded — debt/equity is meaningless, so judge quality on
    # ROE alone and never frame a lender's leverage as a flaw (B02/B05).
    if is_bank:
        if roe is None or roe_med is None:
            return None
        if roe > roe_med * 1.05:
            return SnapshotFact(
                "favor", "quality", "Strong profitability",
                f"Return on equity ({roe:.0f}%) runs ahead of its banking peers — "
                f"a sign of an efficiently-run lender. (Quality)",
                {"roe": roe, "roe_median": roe_med}, "Screener.in", "latest filing",
            )
        if roe < roe_med * 0.95:
            return SnapshotFact(
                "against", "quality", "Profitability trails peers",
                f"Return on equity ({roe:.0f}%) trails its banking peers "
                f"(~{roe_med:.0f}%). (Quality)",
                {"roe": roe, "roe_median": roe_med}, "Screener.in", "latest filing",
            )
        return None

    de = _num((fundamentals or {}).get("debt_equity"))
    de_med = _num((anchors or {}).get("debt_equity_median"))
    if None in (roe, de, roe_med, de_med):
        return None
    strong = roe > roe_med and de < de_med
    weak = roe < roe_med and de > de_med
    if strong:
        return SnapshotFact(
            "favor", "quality", "Profitable and not over-leveraged",
            f"Return on equity ({roe:.0f}%) beats most peers and debt is "
            f"lower than average — a sign of a well-run business. (Quality)",
            {"roe": roe, "debt_equity": de}, "Screener.in", "latest filing",
        )
    if weak:
        return SnapshotFact(
            "against", "quality", "Weaker profitability, more debt",
            f"Return on equity ({roe:.0f}%) trails most peers and debt is "
            f"higher than average. (Quality)",
            {"roe": roe, "debt_equity": de}, "Screener.in", "latest filing",
        )
    return None


def rule_regime(price_action: dict) -> Optional[SnapshotFact]:
    regime = (price_action or {}).get("regime")
    if regime == "HIGH_VOL":
        return SnapshotFact(
            "against", "volatility", "Swinging more than usual",
            "The stock is in a high-volatility phase — bigger daily moves in both "
            "directions, which means more risk. (Volatility)",
            {"regime": regime}, "NSE close", "latest close",
        )
    if regime == "TRENDING":
        return SnapshotFact(
            "favor", "volatility", "Moving in a steady trend",
            "Price is trending rather than chopping around — calmer, more "
            "directional behaviour lately. (Trend)",
            {"regime": regime}, "NSE close", "latest close",
        )
    return None


def rule_price_position(price_action: dict) -> Optional[SnapshotFact]:
    close = _num((price_action or {}).get("close"))
    hi = _num((price_action or {}).get("fifty_two_week_high"))
    lo = _num((price_action or {}).get("fifty_two_week_low"))
    if None in (close, hi, lo) or hi <= lo:
        return None
    if close >= hi * 0.95:
        return SnapshotFact(
            "favor", "price", "Near its 12-month high",
            "Trading within 5% of its highest price in a year — a sign of "
            "sustained demand. (Price strength)",
            {"close": close, "high_52w": hi}, "NSE close", "latest close",
        )
    if close <= lo * 1.05:
        return SnapshotFact(
            "against", "price", "Near its 12-month low",
            "Trading within 5% of its lowest price in a year — persistent "
            "selling pressure. (Price weakness)",
            {"close": close, "low_52w": lo}, "NSE close", "latest close",
        )
    return None


def rule_sentiment(sentiment: dict) -> Optional[SnapshotFact]:
    trend = (sentiment or {}).get("trend")
    label = (sentiment or {}).get("label")
    if trend == "improving" and label == "positive":
        return SnapshotFact(
            "favor", "sentiment", "News mood improving",
            "Recent news coverage has been turning more positive. (Sentiment)",
            {"trend": trend, "label": label}, "news feed", "last 7 days",
        )
    if trend == "deteriorating":
        return SnapshotFact(
            "against", "sentiment", "News mood worsening",
            "Recent news coverage has been turning more negative. (Sentiment)",
            {"trend": trend, "label": label}, "news feed", "last 7 days",
        )
    return None


_PROPLUS = {"pro+", "pro_plus", "proplus"}


def rule_insider(insider_activity: list) -> Optional[SnapshotFact]:
    net = 0
    seen = False
    for ev in insider_activity or []:
        v = _num(ev.get("insider_net_shares"))
        if v is not None and v != 0:
            net += v
            seen = True
    if not seen or net == 0:
        return None
    if net > 0:
        return SnapshotFact(
            "favor", "insider", "Insiders have been buying",
            "Company insiders were net buyers of the stock in the last 30 days — "
            "they often know the business best. (Insider activity)",
            {"net_shares": net}, "NSE insider filings", "last 30 days",
        )
    return SnapshotFact(
        "against", "insider", "Insiders have been selling",
        "Company insiders were net sellers of the stock in the last 30 days. "
        "(Insider activity)",
        {"net_shares": net}, "NSE insider filings", "last 30 days",
    )


def rule_oversold_watch(strategy_blocks: list, symbol: str) -> Optional[SnapshotFact]:
    sig = _find_signal(strategy_blocks, "mean_reversion", symbol)
    if not sig or sig.get("signal") != "BUY":
        return None
    return SnapshotFact(
        "watch", "trend", "Heavily sold off lately",
        "The stock looks oversold on short-term momentum. Sharp sell-offs "
        "sometimes precede a bounce — and sometimes more weakness. Worth "
        "watching, not a signal. (Mean reversion)",
        {"reason": sig.get("reason")}, "strategy:mean_reversion", "latest close",
    )


def rule_event_watch(corporate_actions: list, as_of: str) -> Optional[SnapshotFact]:
    try:
        today = _date.fromisoformat(as_of)
    except (TypeError, ValueError):
        return None
    for ev in corporate_actions or []:
        atype = str(ev.get("action_type", "")).lower()
        if "earnings" not in atype and "result" not in atype and "dividend" not in atype:
            continue
        try:
            d = _date.fromisoformat(str(ev.get("date"))[:10])
        except (TypeError, ValueError):
            continue
        delta = (d - today).days
        if 0 <= delta <= 10:
            kind = "Earnings" if "div" not in atype else "Ex-dividend"
            return SnapshotFact(
                "watch", "event", f"{kind} due in {delta} day{'s' if delta != 1 else ''}",
                f"{kind} is coming up — events like this can move the price "
                f"sharply in either direction. (Upcoming event)",
                {"date": str(d), "action_type": ev.get("action_type")},
                "NSE corporate actions", str(d),
            )
    return None


def _extract_direction(pred: dict) -> Optional[str]:
    """Defensively pull a BUY/SELL direction out of a loosely-typed prediction dict."""
    if not isinstance(pred, dict):
        return None
    if str(pred.get("status", "")).upper() == "NO_TRADE":
        return None
    for key in ("direction", "signal", "prediction", "label"):
        val = str(pred.get(key, "")).upper()
        if val in ("BUY", "UP", "LONG", "BULLISH"):
            return "BUY"
        if val in ("SELL", "DOWN", "SHORT", "BEARISH"):
            return "SELL"
    # nested per-horizon dicts
    for v in pred.values():
        if isinstance(v, dict):
            d = _extract_direction(v)
            if d:
                return d
    return None


def rule_ml(prediction: dict, tier: str) -> Optional[SnapshotFact]:
    if (tier or "").lower() not in _PROPLUS:
        return None
    direction = _extract_direction(prediction)
    if direction is None:
        return None
    conf = _num((prediction or {}).get("confidence"))
    conf_txt = f" (model confidence {conf:.0f}%)" if conf is not None and 0 <= conf <= 100 else ""
    if direction == "BUY":
        return SnapshotFact(
            "favor", "ml", "Model leans positive",
            f"Stoxy's calibrated model — shown only where it passes our accuracy "
            f"gates — currently leans positive for the near term{conf_txt}. (ML view)",
            {"direction": direction, "confidence": conf}, "Stoxy ML", "latest close",
        )
    return SnapshotFact(
        "against", "ml", "Model leans negative",
        f"Stoxy's calibrated model — shown only where it passes our accuracy "
        f"gates — currently leans negative for the near term{conf_txt}. (ML view)",
        {"direction": direction, "confidence": conf}, "Stoxy ML", "latest close",
    )


def classify_all(
    digest: dict,
    strategy_blocks: list,
    symbol: str,
    *,
    prediction: Optional[dict] = None,
    tier: str = "free",
) -> list:
    """Run every rule and return the non-None SnapshotFacts."""
    pa = digest.get("price_action", {}) or {}
    # A populated bank_metrics block (gross/net NPA etc.) marks a lender — quality
    # is then judged on ROE alone, never on the (meaningless) debt/equity (B02/B05).
    is_bank = bool(digest.get("bank_metrics"))
    candidates = [
        rule_momentum(strategy_blocks, symbol),
        rule_value(digest.get("fundamentals", {}), digest.get("fundamental_anchors", {})),
        rule_quality(digest.get("fundamentals", {}), digest.get("fundamental_anchors", {}), is_bank=is_bank),
        rule_regime(pa),
        rule_price_position(pa),
        rule_sentiment(digest.get("sentiment", {})),
        rule_insider(digest.get("insider_activity", [])),
        rule_oversold_watch(strategy_blocks, symbol),
        rule_event_watch(digest.get("corporate_actions", []), pa.get("as_of_date", "")),
        rule_ml(prediction or {}, tier),
    ]
    return [f for f in candidates if f is not None]


def build_synthesis(tailwinds: list, headwinds: list) -> str:
    """One descriptive line naming the tension. Never prescriptive."""
    nf, nh = len(tailwinds), len(headwinds)
    if nf and nh:
        return (
            f"{nf} force{'s' if nf != 1 else ''} working in its favor, "
            f"{nh} working against — the picture is mixed, so weigh which side "
            f"matters more for your own goals."
        )
    if nf and not nh:
        return (
            f"The readings lean supportive right now ({nf} in its favor, none "
            f"clearly against) — though no single stock is without risk."
        )
    if nh and not nf:
        return (
            f"The readings lean cautious right now ({nh} working against it, none "
            f"clearly in favor)."
        )
    return "Not much stands out either way at the moment."
