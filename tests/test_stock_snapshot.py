# tests/test_stock_snapshot.py
import pytest
from services.signaling.snapshot_rules import SnapshotFact, StockSnapshot

pytestmark = [pytest.mark.unit]


def test_snapshot_fact_to_dict():
    f = SnapshotFact(
        direction="favor", factor="momentum", label="Strong 12-month run",
        plain_english="Up 18% over the past year.", evidence={"pct": 18.0},
        source="strategy:nifty_momentum", freshness="2026-06-11",
    )
    d = f.to_dict()
    assert d["direction"] == "favor"
    assert d["factor"] == "momentum"
    assert d["label"] == "Strong 12-month run"
    assert d["evidence"] == {"pct": 18.0}


def test_stock_snapshot_to_dict_splits_columns():
    favor = SnapshotFact("favor", "momentum", "L", "p", {}, "s", "f")
    against = SnapshotFact("against", "value", "L", "p", {}, "s", "f")
    watch = SnapshotFact("watch", "event", "L", "p", {}, "s", "f")
    snap = StockSnapshot(
        symbol="RELIANCE", as_of="2026-06-11", synced_at="NSE close · 2026-06-11",
        tailwinds=[favor], headwinds=[against], watch=[watch], synthesis="One each.",
    )
    d = snap.to_dict()
    assert d["symbol"] == "RELIANCE"
    assert len(d["tailwinds"]) == 1 and d["tailwinds"][0]["direction"] == "favor"
    assert len(d["headwinds"]) == 1 and d["headwinds"][0]["direction"] == "against"
    assert len(d["watch"]) == 1
    assert d["synthesis"] == "One each."


# ---------------------------------------------------------------------------
# Task 2 — signal-finder helper + momentum rule
# ---------------------------------------------------------------------------
from services.signaling.snapshot_rules import _find_signal, rule_momentum


def _strat(strategy, signal, symbol="RELIANCE", **extra):
    return {"strategy": strategy, "signals": [
        {"symbol": symbol, "signal": signal, "strategy": strategy, **extra}
    ]}


def test_find_signal_returns_matching_entry():
    blocks = [_strat("nifty_momentum", "BUY", raw_momentum_pct=18.0)]
    sig = _find_signal(blocks, "nifty_momentum", "RELIANCE")
    assert sig is not None and sig["signal"] == "BUY"


def test_find_signal_missing_returns_none():
    assert _find_signal([], "nifty_momentum", "RELIANCE") is None


def test_rule_momentum_buy_is_favor():
    blocks = [_strat("nifty_momentum", "BUY", raw_momentum_pct=18.0)]
    fact = rule_momentum(blocks, "RELIANCE")
    assert fact is not None
    assert fact.direction == "favor"
    assert fact.factor == "momentum"
    assert "18" in fact.plain_english


def test_rule_momentum_sell_is_against():
    blocks = [_strat("nifty_momentum", "SELL", raw_momentum_pct=-22.0)]
    fact = rule_momentum(blocks, "RELIANCE")
    assert fact is not None and fact.direction == "against"


def test_rule_momentum_hold_is_none():
    blocks = [_strat("nifty_momentum", "HOLD", raw_momentum_pct=3.0)]
    assert rule_momentum(blocks, "RELIANCE") is None


def test_rule_momentum_negative_return_is_against_even_when_buy_signal():
    # Regression: nifty_momentum flags BUY by relative rank, so a stock down
    # 55% can carry a BUY signal. Classify by the actual return — a faller is a
    # headwind, and the copy must say "Down", never "Up".
    blocks = [_strat("nifty_momentum", "BUY", raw_momentum_pct=-54.89)]
    fact = rule_momentum(blocks, "RELIANCE")  # _strat defaults symbol=RELIANCE
    assert fact is not None
    assert fact.direction == "against"
    assert "Down 55%" in fact.plain_english
    assert "Up" not in fact.plain_english


def test_rule_momentum_flat_return_is_none():
    # |return| under the threshold → omit rather than overclaim a "strong run".
    blocks = [_strat("nifty_momentum", "BUY", raw_momentum_pct=6.14)]
    assert rule_momentum(blocks, "RELIANCE") is None


# ---------------------------------------------------------------------------
# Task 3 — fundamentals rules: value + quality
# ---------------------------------------------------------------------------
from services.signaling.snapshot_rules import rule_value, rule_quality


def test_rule_value_cheap_is_favor():
    fund = {"pe_ratio": 16.0}
    anchors = {"pe_median": 20.0}
    fact = rule_value(fund, anchors)
    assert fact is not None and fact.direction == "favor"
    assert fact.factor == "value"


def test_rule_value_pricey_is_against():
    fact = rule_value({"pe_ratio": 24.0}, {"pe_median": 19.0})
    assert fact is not None and fact.direction == "against"
    assert "19" in fact.plain_english  # cites the peer median


def test_rule_value_in_line_is_none():
    assert rule_value({"pe_ratio": 20.0}, {"pe_median": 20.0}) is None


def test_rule_value_prefers_sector_median_over_universe(  # B02/B03
):
    # When a sector-peer median is present, the snapshot must benchmark against the
    # SECTOR (the correct peer group), not the whole universe.
    fund = {"pe_ratio": 14.0}
    anchors = {"pe_median": 28.0, "sector_pe_median": 15.0}
    fact = rule_value(fund, anchors)
    assert fact is not None and fact.direction == "favor"
    assert "15" in fact.plain_english          # sector median, not 28
    assert "28" not in fact.plain_english
    assert "sector" in fact.plain_english.lower()


def test_rule_value_falls_back_to_universe_when_no_sector():
    # Back-compat: no sector_pe_median → still uses the universe median.
    fact = rule_value({"pe_ratio": 16.0}, {"pe_median": 20.0})
    assert fact is not None and fact.direction == "favor"


def test_rule_value_missing_data_is_none():
    assert rule_value({"pe_ratio": None}, {"pe_median": 20.0}) is None
    assert rule_value({"pe_ratio": 20.0}, {}) is None


# ROE in the digest is stored in PERCENT (e.g. 51.8 == 51.8%), not as a
# fraction — the display must render it as-is, never ×100.
def test_rule_quality_strong_is_favor():
    fund = {"roe": 52.0, "debt_equity": 0.1}
    anchors = {"roe_median": 16.0, "debt_equity_median": 0.6}
    fact = rule_quality(fund, anchors)
    assert fact is not None and fact.direction == "favor"
    assert "52%" in fact.plain_english        # not 5200%
    assert "5200%" not in fact.plain_english


def test_rule_quality_weak_is_against():
    fund = {"roe": 5.0, "debt_equity": 1.2}
    anchors = {"roe_median": 16.0, "debt_equity_median": 0.6}
    fact = rule_quality(fund, anchors)
    assert fact is not None and fact.direction == "against"
    assert "5%" in fact.plain_english          # not 500%


def test_rule_quality_mixed_is_none():
    # high ROE but also high debt → not a clean call → omit
    fund = {"roe": 20.0, "debt_equity": 1.2}
    anchors = {"roe_median": 16.0, "debt_equity_median": 0.6}
    assert rule_quality(fund, anchors) is None


def test_rule_quality_bank_judged_on_roe_not_debt():  # B02/B05
    # Banks are deposit-funded — D/E is meaningless. A bank with above-sector ROE
    # but a high D/E must NOT be tagged "more debt"; it should read as favor on ROE.
    fund = {"roe": 18.0, "debt_equity": 9.0}
    anchors = {"roe_median": 14.0, "sector_roe_median": 14.0, "debt_equity_median": 0.6}
    fact = rule_quality(fund, anchors, is_bank=True)
    assert fact is not None and fact.direction == "favor"
    assert "debt" not in fact.plain_english.lower()    # never frames bank leverage as a flaw


def test_rule_quality_bank_weak_roe_is_against_without_debt_language():
    fund = {"roe": 9.0, "debt_equity": 9.0}
    anchors = {"sector_roe_median": 15.0, "roe_median": 16.0, "debt_equity_median": 0.6}
    fact = rule_quality(fund, anchors, is_bank=True)
    assert fact is not None and fact.direction == "against"
    assert "debt" not in fact.plain_english.lower()


# ---------------------------------------------------------------------------
# Task 4 — price-action rules: regime, 52w position, sentiment
# ---------------------------------------------------------------------------
from services.signaling.snapshot_rules import (
    rule_regime, rule_price_position, rule_sentiment,
)


def test_rule_regime_high_vol_is_against():
    fact = rule_regime({"regime": "HIGH_VOL"})
    assert fact is not None and fact.direction == "against"
    assert fact.factor == "volatility"


def test_rule_regime_trending_is_favor():
    fact = rule_regime({"regime": "TRENDING"})
    assert fact is not None and fact.direction == "favor"


def test_rule_regime_sideways_is_none():
    assert rule_regime({"regime": "SIDEWAYS"}) is None


def test_rule_price_position_near_high_is_favor():
    pa = {"close": 98.0, "fifty_two_week_high": 100.0, "fifty_two_week_low": 60.0}
    fact = rule_price_position(pa)
    assert fact is not None and fact.direction == "favor"


def test_rule_price_position_near_low_is_against():
    pa = {"close": 62.0, "fifty_two_week_high": 100.0, "fifty_two_week_low": 60.0}
    fact = rule_price_position(pa)
    assert fact is not None and fact.direction == "against"


def test_rule_price_position_mid_is_none():
    pa = {"close": 80.0, "fifty_two_week_high": 100.0, "fifty_two_week_low": 60.0}
    assert rule_price_position(pa) is None


def test_rule_sentiment_improving_positive_is_favor():
    fact = rule_sentiment({"trend": "improving", "label": "positive"})
    assert fact is not None and fact.direction == "favor"


def test_rule_sentiment_deteriorating_is_against():
    fact = rule_sentiment({"trend": "deteriorating", "label": "negative"})
    assert fact is not None and fact.direction == "against"


def test_rule_sentiment_stable_is_none():
    assert rule_sentiment({"trend": "stable", "label": "neutral"}) is None
    assert rule_sentiment({"trend": "unavailable"}) is None


# ---------------------------------------------------------------------------
# Task 5 — insider, oversold-watch, event-watch, ML rules
# ---------------------------------------------------------------------------
from services.signaling.snapshot_rules import (
    rule_insider, rule_oversold_watch, rule_event_watch, rule_ml,
)


def test_rule_insider_net_buying_is_favor():
    activity = [
        {"date": "2026-06-01", "insider_net_shares": 5000, "avg_insider_price": 100},
        {"date": "2026-06-03", "insider_net_shares": 2000, "avg_insider_price": 101},
    ]
    fact = rule_insider(activity)
    assert fact is not None and fact.direction == "favor"


def test_rule_insider_net_selling_is_against():
    activity = [{"date": "2026-06-01", "insider_net_shares": -8000, "avg_insider_price": 100}]
    fact = rule_insider(activity)
    assert fact is not None and fact.direction == "against"


def test_rule_insider_empty_is_none():
    assert rule_insider([]) is None
    assert rule_insider(None) is None


def test_rule_oversold_watch_fires_on_mean_reversion_buy():
    blocks = [{"strategy": "mean_reversion", "signals": [
        {"symbol": "RELIANCE", "signal": "BUY", "strategy": "mean_reversion",
         "reason": "RSI 27, oversold"}]}]
    fact = rule_oversold_watch(blocks, "RELIANCE")
    assert fact is not None and fact.direction == "watch"


def test_rule_oversold_watch_none_when_no_buy():
    blocks = [{"strategy": "mean_reversion", "signals": [
        {"symbol": "RELIANCE", "signal": "HOLD", "strategy": "mean_reversion"}]}]
    assert rule_oversold_watch(blocks, "RELIANCE") is None


def test_rule_event_watch_upcoming_earnings():
    actions = [{"date": "2026-06-15", "action_type": "Earnings",
                "description": "Q1 results"}]
    fact = rule_event_watch(actions, as_of="2026-06-11")
    assert fact is not None and fact.direction == "watch"
    assert fact.factor == "event"


def test_rule_event_watch_old_action_is_none():
    actions = [{"date": "2026-05-01", "action_type": "Earnings", "description": "x"}]
    assert rule_event_watch(actions, as_of="2026-06-11") is None


def test_rule_ml_buy_is_favor_for_proplus():
    fact = rule_ml({"direction": "UP", "confidence": 62.0}, tier="pro+")
    assert fact is not None and fact.direction == "favor" and fact.factor == "ml"
    assert "62" in fact.plain_english


def test_rule_ml_no_trade_is_none():
    assert rule_ml({"direction": "NO_TRADE"}, tier="pro+") is None


def test_rule_ml_non_proplus_is_none():
    assert rule_ml({"direction": "UP", "confidence": 62.0}, tier="pro") is None
    assert rule_ml({"direction": "UP", "confidence": 62.0}, tier="free") is None


# ---------------------------------------------------------------------------
# Task 6 — classify_all aggregator + build_synthesis
# ---------------------------------------------------------------------------
from services.signaling.snapshot_rules import classify_all, build_synthesis


def test_classify_all_splits_and_synthesizes():
    digest = {
        "price_action": {"regime": "TRENDING", "close": 98.0,
                          "fifty_two_week_high": 100.0, "fifty_two_week_low": 60.0,
                          "as_of_date": "2026-06-11"},
        "sentiment": {"trend": "improving", "label": "positive"},
        "fundamentals": {"pe_ratio": 24.0, "roe": 5.0, "debt_equity": 1.2},
        "fundamental_anchors": {"pe_median": 19.0, "roe_median": 16.0,
                                "debt_equity_median": 0.6},
        "insider_activity": [],
        "corporate_actions": [],
    }
    blocks = [{"strategy": "nifty_momentum", "signals": [
        {"symbol": "RELIANCE", "signal": "BUY", "strategy": "nifty_momentum",
         "raw_momentum_pct": 18.0}]}]
    facts = classify_all(digest, blocks, "RELIANCE", prediction=None, tier="free")
    dirs = {f.factor: f.direction for f in facts}
    # momentum/regime/price/sentiment favor; value/quality against
    assert dirs["momentum"] == "favor"
    assert dirs["value"] == "against"
    assert dirs["quality"] == "against"
    assert "ml" not in dirs  # free tier, no prediction


def test_build_synthesis_names_the_tension():
    favor = [SnapshotFact("favor", "momentum", "L", "p", {}, "s", "f")]
    against = [SnapshotFact("against", "value", "L", "p", {}, "s", "f")]
    text = build_synthesis(favor, against)
    assert "1" in text  # mentions counts
    assert text  # non-empty descriptive line


def test_build_synthesis_all_favor():
    favor = [SnapshotFact("favor", "momentum", "L", "p", {}, "s", "f")]
    text = build_synthesis(favor, [])
    assert text


def test_build_synthesis_all_against():
    h1 = SnapshotFact("against", "value", "L", "p", {}, "s", "f")
    h2 = SnapshotFact("against", "quality", "L", "p", {}, "s", "f")
    text = build_synthesis([], [h1, h2])
    assert text
    assert "2" in text


def test_rule_price_position_zero_range_is_none():
    assert rule_price_position({"close": 80.0, "fifty_two_week_high": 100.0, "fifty_two_week_low": 100.0}) is None


# ---------------------------------------------------------------------------
# Task 7 — build_stock_snapshot synthesizer
# ---------------------------------------------------------------------------
from unittest.mock import patch
from services.signaling import stock_snapshot as ss


def test_build_stock_snapshot_happy_path():
    digest = {
        "symbol": "RELIANCE",
        "price_action": {"regime": "TRENDING", "close": 98.0,
                         "fifty_two_week_high": 100.0, "fifty_two_week_low": 60.0,
                         "as_of_date": "2026-06-11"},
        "sentiment": {"trend": "improving", "label": "positive"},
        "fundamentals": {"pe_ratio": 24.0, "roe": 5.0, "debt_equity": 1.2},
        "fundamental_anchors": {"pe_median": 19.0, "roe_median": 16.0,
                                "debt_equity_median": 0.6},
        "insider_activity": [], "corporate_actions": [],
    }
    blocks = [{"strategy": "nifty_momentum", "signals": [
        {"symbol": "RELIANCE", "signal": "BUY", "strategy": "nifty_momentum",
         "raw_momentum_pct": 18.0}]}]
    with patch.object(ss, "build_symbol_digest", return_value=digest), \
         patch.object(ss, "get_all_strategy_signals", return_value=blocks):
        snap = ss.build_stock_snapshot("RELIANCE", tier="free")
    assert snap is not None
    d = snap.to_dict()
    assert d["symbol"] == "RELIANCE"
    assert len(d["tailwinds"]) >= 1
    assert len(d["headwinds"]) >= 1
    assert d["synthesis"]
    assert d["as_of"] == "2026-06-11"


def test_build_stock_snapshot_returns_none_on_empty_digest():
    with patch.object(ss, "build_symbol_digest", return_value={"error": "no data"}), \
         patch.object(ss, "get_all_strategy_signals", return_value=[]):
        assert ss.build_stock_snapshot("BOGUS", tier="free") is None


def test_build_stock_snapshot_swallows_exceptions():
    with patch.object(ss, "build_symbol_digest", side_effect=RuntimeError("boom")):
        assert ss.build_stock_snapshot("RELIANCE", tier="free") is None


def test_maybe_prediction_extracts_h5():
    core = {"horizons": {5: {"direction": "UP", "confidence": 60.0}}}
    with patch("stocks.models.predict_xgboost.predict_xgboost_core", return_value=core):
        out = ss._maybe_prediction("RELIANCE", "pro+")
    assert out == {"direction": "UP", "confidence": 60.0}
    assert ss._maybe_prediction("RELIANCE", "free") is None


# ---------------------------------------------------------------------------
# Task 8 — wire stock_snapshot into orchestrator + chat response
# ---------------------------------------------------------------------------
import inspect
from services.assistant import orchestrator as orch


def test_run_chat_accepts_tier_kwarg():
    sig = inspect.signature(orch.run_chat)
    assert "tier" in sig.parameters


def test_orchestrator_builds_snapshot_payload():
    from services.signaling.snapshot_rules import StockSnapshot, SnapshotFact
    snap = StockSnapshot(
        symbol="RELIANCE", as_of="2026-06-11", synced_at="NSE close · 2026-06-11",
        tailwinds=[SnapshotFact("favor", "momentum", "L", "p", {}, "s", "f")],
        headwinds=[SnapshotFact("against", "value", "L", "p", {}, "s", "f")],
        watch=[], synthesis="mixed",
    )
    payload = orch._stock_snapshot_payload("RELIANCE", "pro+",
                                           _builder=lambda s, tier: snap)
    assert payload is not None
    assert payload["symbol"] == "RELIANCE"
    assert payload["tailwinds"][0]["factor"] == "momentum"


def test_orchestrator_snapshot_payload_none_when_no_symbol():
    assert orch._stock_snapshot_payload(None, "free", _builder=lambda s, tier: None) is None


def test_extract_symbol_uses_only_latest_user_message():
    # Regression: a stock named in an EARLIER turn must not leak onto an unrelated
    # follow-up like "what is P/E?", or the snapshot card renders for the wrong stock.
    hist = [
        {"role": "user", "content": "Tell me about TCS"},
        {"role": "assistant", "content": "..."},
        {"role": "user", "content": "what is P/E means here?"},
    ]
    assert orch._extract_symbol_from_messages(hist) is None
    # A symbol in the current message is still picked up.
    assert orch._extract_symbol_from_messages(
        hist + [{"role": "user", "content": "and HDFCBANK?"}]
    ) == "HDFCBANK"
    assert orch._extract_symbol_from_messages(
        [{"role": "user", "content": "Tell me about TCS"}]
    ) == "TCS"
