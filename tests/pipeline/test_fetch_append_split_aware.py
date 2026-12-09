# tests/pipeline/test_fetch_append_split_aware.py
import pandas as pd
from stocks.data_ingestion.fetch_stocks_ohlcv import _overlap_divergence

def test_overlap_matches_returns_near_one():
    ex = pd.DataFrame({"Date": pd.to_datetime(["2025-01-01","2025-01-02"]), "close":[100.0,101.0]})
    nw = pd.DataFrame({"Date": pd.to_datetime(["2025-01-02","2025-01-03"]), "close":[101.0,102.0]})
    assert abs(_overlap_divergence(ex, nw) - 1.0) < 0.01

def test_overlap_split_returns_ratio():
    ex = pd.DataFrame({"Date": pd.to_datetime(["2025-01-01","2025-01-02"]), "close":[2000.0,2010.0]})
    nw = pd.DataFrame({"Date": pd.to_datetime(["2025-01-02","2025-01-03"]), "close":[402.0,404.0]})  # 5x split
    assert _overlap_divergence(ex, nw) > 4.5  # ~5

def test_overlap_no_common_dates_returns_one():
    ex = pd.DataFrame({"Date": pd.to_datetime(["2025-01-01"]), "close":[100.0]})
    nw = pd.DataFrame({"Date": pd.to_datetime(["2025-02-01"]), "close":[105.0]})
    assert _overlap_divergence(ex, nw) == 1.0
