# tests/unit/test_integrity_checks.py
import pandas as pd
import pytest
from datetime import date
from stocks.data_validation.integrity_checks import (
    Anomaly, detect_discontinuities, detect_staleness, detect_sanity,
    resolve_asset_class,
)

def _series(dates, closes):
    return pd.DataFrame({"date": pd.to_datetime(dates), "close": closes})

def test_real_split_with_matching_corp_action_is_real_split():
    df = _series(["2025-01-01", "2025-01-02"], [2000.0, 400.0])  # 5x drop
    corp = pd.DataFrame({"ticker": ["KOTAKBANK"], "date": pd.to_datetime(["2025-01-02"]), "ratio": [5.0]})
    out = detect_discontinuities(df, corp, symbol="KOTAKBANK", asset_class="stock", threshold_pct=0.25, match_window=5)
    assert len(out) == 1 and out[0].kind == "real_split"
    assert out[0].suggested_action == "refetch"  # residual jump present

def test_unbacked_discontinuity_when_no_corp_action():
    df = _series(["2025-01-01", "2025-01-02"], [2000.0, 400.0])
    corp = pd.DataFrame(columns=["ticker", "date", "ratio"])  # empty (the KOTAKBANK case)
    out = detect_discontinuities(df, corp, symbol="KOTAKBANK", asset_class="stock", threshold_pct=0.25, match_window=5)
    assert len(out) == 1 and out[0].kind == "unbacked_discontinuity"
    assert out[0].suggested_action == "refetch"

def test_index_big_move_is_impossible_no_corp_check():
    df = _series(["2025-01-01", "2025-01-02"], [40000.0, 9000.0])  # -77%
    out = detect_discontinuities(df, None, symbol="CNXMEDIA", asset_class="index", threshold_pct=0.20, match_window=5)
    assert len(out) >= 1 and out[0].kind == "impossible_move"

def test_index_signflip_cluster_flagged():
    df = _series(
        ["2025-01-01","2025-01-02","2025-01-03","2025-01-04"],
        [10000.0, 25000.0, 10000.0, 26000.0],  # +150%, -60%, +160% thrash
    )
    out = detect_discontinuities(df, None, symbol="CNXREALTY", asset_class="index", threshold_pct=0.20, match_window=5, signflip_pct=0.40, signflip_window=5)
    assert any(a.kind == "impossible_move" for a in out)

def test_clean_series_no_anomalies():
    df = _series(["2025-01-01","2025-01-02","2025-01-03"], [100.0, 101.0, 99.5])
    out = detect_discontinuities(df, None, symbol="TCS", asset_class="stock", threshold_pct=0.25, match_window=5)
    assert out == []

def test_staleness_uses_trading_days():
    df = _series(["2025-01-01"], [100.0])
    fake_between = lambda a, b: [date(2025,1,2), date(2025,1,3), date(2025,1,6)]  # 3 sessions after
    a = detect_staleness(df, nse_today=date(2025,1,6), max_lag_trading_days=2, trading_days_between=fake_between)
    assert a is not None and a.kind == "stale"

def test_staleness_within_grace_is_clean():
    df = _series(["2025-01-03"], [100.0])
    fake_between = lambda a, b: [date(2025,1,6)]  # 1 session after
    assert detect_staleness(df, nse_today=date(2025,1,6), max_lag_trading_days=2, trading_days_between=fake_between) is None

def test_sanity_flags_high_lt_low_and_negative():
    df = pd.DataFrame({"date": pd.to_datetime(["2025-01-01","2025-01-02"]),
                       "open":[100,100],"high":[90,100],"low":[95,99],"close":[-5,100],"volume":[1,1]})
    out = detect_sanity(df)
    kinds = {a.detail for a in out}
    assert any("high<low" in d for d in kinds)
    assert any("non-positive" in d for d in kinds)

def test_resolve_asset_class():
    cfg = {"data_quality": {"index_symbols": ["NSEBANK", "CNXIT"]}}
    assert resolve_asset_class("CNXIT", cfg) == "index"
    assert resolve_asset_class("KOTAKBANK", cfg) == "stock"

def test_empty_and_single_row_safe():
    # neither empty nor single-row frames should crash; both return no discontinuities
    empty = pd.DataFrame({"date": pd.to_datetime([]), "close": []})
    one = _series(["2025-01-01"], [100.0])
    for df in (empty, one):
        assert detect_discontinuities(df, None, symbol="X", asset_class="stock", threshold_pct=0.25, match_window=5) == []
        assert detect_discontinuities(df, None, symbol="X", asset_class="index", threshold_pct=0.20, match_window=5) == []

def test_zero_prior_close_no_inf_discontinuity():
    # a 0 -> 100 move yields inf pct_change; it must NOT surface as an "inf%" discontinuity
    # (detect_sanity owns the non-positive-price flag instead)
    df = _series(["2025-01-01", "2025-01-02"], [0.0, 100.0])
    out = detect_discontinuities(df, None, symbol="X", asset_class="index", threshold_pct=0.20, match_window=5)
    assert out == []
    assert any("non-positive" in a.detail for a in detect_sanity(df))

def test_future_dated_row_flagged_stale():
    df = _series(["2025-01-03", "2030-01-01"], [100.0, 101.0])  # last row far in the future
    a = detect_staleness(df, nse_today=date(2025, 1, 6), max_lag_trading_days=2,
                         trading_days_between=lambda x, y: [])
    assert a is not None and a.kind == "stale" and "future" in a.detail
