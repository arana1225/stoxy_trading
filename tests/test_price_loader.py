from __future__ import annotations
from datetime import date
from pathlib import Path
import sys
import pandas as pd
sys.path.insert(0, str(Path(__file__).parent.parent))

from services.portfolio import price_loader as pl


def test_normalize_symbol_frame_lowercases_and_dates():
    raw = pd.DataFrame({"Date": ["2026-01-01", "2026-01-02"], "close": [100.0, 110.0]})
    s = pl._normalize(raw, date_col="Date", close_col="close")
    assert list(s.index) == [date(2026, 1, 1), date(2026, 1, 2)]
    assert s.loc[date(2026, 1, 2)] == 110.0


def test_close_on_or_before_returns_last_available():
    raw = pd.DataFrame({"Date": ["2026-01-01", "2026-01-03"], "close": [100.0, 120.0]})
    s = pl._normalize(raw, date_col="Date", close_col="close")
    # 2026-01-02 has no row → use last available (2026-01-01)
    assert pl.close_on_or_before(s, date(2026, 1, 2)) == 100.0
    assert pl.close_on_or_before(s, date(2026, 1, 3)) == 120.0
    assert pl.close_on_or_before(s, date(2025, 12, 31)) is None
