"""
Sector rotation must never serve impossible sectoral-index returns (Y22).

Root cause (2026-06-16, a regression of the 2026-06-02 corruption): a bad daily
EOD fetch wrote garbage trailing bars into sectoral-index OHLCV parquets
(CNXPSE spiked ~4x → +294% 3m; CNXENERGY halved → -57% 3m). The rotation calc
faithfully relayed the garbage.

Guardrails (read-time, no network, self-healing):
  - _sanitize_index_close drops any bar with an impossible daily move (>25%);
    index circuit breakers cap real moves near 20%.
  - get_rotation_snapshot falls back / suppresses when a 3m return is still
    implausible (>75% in a quarter is a data error, not a rally).
"""
import numpy as np
import pytest
import pandas as pd

import services.sectors.sector_service as ss


def _series(closes):
    return pd.DataFrame({
        "Date": pd.date_range("2026-01-01", periods=len(closes), freq="D"),
        "close": [float(c) for c in closes],
    })


def test_sanitize_drops_trailing_spike():
    # CNXPSE-shaped: clean run then a ~4x spike on the last bar.
    df = _series([100, 101, 102, 103, 410])
    out = ss._sanitize_index_close(df)
    assert out["close"].tolist() == [100, 101, 102, 103]   # spike removed


def test_sanitize_drops_crash_bar():
    # CNXENERGY-shaped: clean run then a ~54% crash on the last bar.
    df = _series([100, 101, 102, 103, 47])
    out = ss._sanitize_index_close(df)
    assert 47 not in out["close"].tolist()


def test_sanitize_keeps_normal_volatility():
    # Real daily index moves (<25%) must be preserved untouched.
    closes = [100, 103, 99, 105, 101, 108]
    df = _series(closes)
    out = ss._sanitize_index_close(df)
    assert out["close"].tolist() == [float(c) for c in closes]


@pytest.mark.requires_generated_data
def test_real_rotation_snapshot_within_plausible_band():
    """Integration against live parquets: no sector may report an impossible 3m."""
    snap = ss.get_rotation_snapshot()
    assert snap, "rotation snapshot should not be empty"
    for row in snap:
        r = row["return_3m_pct"]
        assert -75.0 <= r <= 75.0, f"{row['sector']} served implausible 3m return {r}%"


# --- Ingestion-side guard: corrupt bars must never be persisted -------------

def test_ingestion_drops_implausible_bar_before_write():
    from stocks.data_ingestion.fetch_sector_indices import _drop_implausible_bars
    df = pd.DataFrame({
        "Date": pd.date_range("2026-06-01", periods=5, freq="D"),
        "close": [100.0, 101.0, 102.0, 103.0, 410.0],  # 4x spike on last bar
    })
    clean, n = _drop_implausible_bars(df)
    assert n == 1
    assert 410.0 not in clean["close"].tolist()


def test_ingestion_keeps_clean_series():
    from stocks.data_ingestion.fetch_sector_indices import _drop_implausible_bars
    df = pd.DataFrame({
        "Date": pd.date_range("2026-06-01", periods=4, freq="D"),
        "close": [100.0, 103.0, 99.0, 105.0],
    })
    clean, n = _drop_implausible_bars(df)
    assert n == 0


# --- CD1 (2026-06-18): sustained level shift + wrong-index contamination ------
#
# Root cause discovered: yfinance served DUPLICATE historical data for several
# ^CNX* index tickers (8/11 indices were duplicate pairs, e.g. CNXIT held NSEBANK
# data; CNXMETAL held CNXAUTO data). A daily-move filter cannot catch either a
# sustained 2-bar level shift (the move relative to the first bad bar is small)
# or a wrong-but-plausible WHOLE series. These tests lock the two structural
# guards that do.


def test_sanitize_peels_sustained_level_shift():
    # CNXPHARMA-shaped: clean run then a 2-bar shift to ~half. A single pass drops
    # only the first shifted bar and leaves a 102 -> 51 discontinuity; the
    # iterative sanitizer must peel BOTH so no fake -50% return survives.
    df = _series([100, 101, 102, 50, 51])
    out = ss._sanitize_index_close(df)
    assert 50 not in out["close"].tolist()
    assert 51 not in out["close"].tolist()
    assert out["close"].tolist() == [100, 101, 102]


def test_ingestion_peels_sustained_level_shift():
    from stocks.data_ingestion.fetch_sector_indices import _drop_implausible_bars
    df = pd.DataFrame({
        "Date": pd.date_range("2026-06-01", periods=5, freq="D"),
        "close": [100.0, 101.0, 102.0, 50.0, 51.0],
    })
    clean, n = _drop_implausible_bars(df)
    assert n == 2
    assert 50.0 not in clean["close"].tolist()
    assert 51.0 not in clean["close"].tolist()


def _write_index(ohlcv_dir, key, closes):
    import os
    df = pd.DataFrame({
        "Date": pd.date_range("2020-01-01", periods=len(closes), freq="D"),
        "close": [float(c) for c in closes],
    })
    df.to_parquet(os.path.join(ohlcv_dir, f"{key}_ohlcv.parquet"), index=False)


def test_contamination_detector_flags_duplicate_and_spares_distinct(tmp_path, monkeypatch):
    """A wrong-index fetch (one index file holding another's series, even shifted)
    must be flagged; genuinely distinct indices must not. Lag-invariant: the
    duplicate here is a 1-day shift of the other (CNXMETAL == CNXAUTO[i-1])."""
    import os
    ohlcv = str(tmp_path)
    base = [1000 + i * 3 for i in range(120)]          # CNXAUTO real-ish
    _write_index(ohlcv, "CNXAUTO", base)
    _write_index(ohlcv, "CNXMETAL", base[:-1])         # 1-day-shifted copy of AUTO
    _write_index(ohlcv, "CNXPSE", [5000 + i * 7 for i in range(120)])  # distinct

    # Only enumerate the three sectors we wrote, so missing files don't interfere.
    monkeypatch.setattr(ss, "load_sector_taxonomy", lambda: {"mapping": {
        "X": {"sector": "Consumer Discretionary"},
        "Y": {"sector": "Materials"},
        "Z": {"sector": "Utilities"},
    }})
    ss._contam_cache.clear()
    flagged = ss._contaminated_index_symbols(ohlcv)
    assert "CNXAUTO" in flagged and "CNXMETAL" in flagged   # duplicate pair
    assert "CNXPSE" not in flagged                          # distinct, trusted


def test_contaminated_index_load_returns_none(tmp_path, monkeypatch):
    """_load_index_df must refuse a contaminated index (→ constituent fallback)."""
    import os
    ohlcv = str(tmp_path)
    base = [1000 + i * 3 for i in range(120)]
    _write_index(ohlcv, "CNXAUTO", base)
    _write_index(ohlcv, "CNXMETAL", base[:-1])
    monkeypatch.setattr(ss, "load_sector_taxonomy", lambda: {"mapping": {
        "X": {"sector": "Consumer Discretionary"},
        "Y": {"sector": "Materials"},
    }})
    ss._contam_cache.clear()
    # Materials maps to ^CNXMETAL — contaminated → None (forces constituent path).
    assert ss._load_index_df("Materials", ohlcv) is None


# --- Constituent cross-validation: a wrong-but-plausible single index ---------
#
# The duplicate detector + sanitizer can't catch an index that yfinance returns
# wrong-but-internally-consistent and matching no other fetched index. The
# independent constituent return is the referee: trust the index only when the two
# agree, else serve constituents.

def test_rotation_distrusts_index_that_disagrees_with_constituents(tmp_path, monkeypatch):
    import os
    ohlcv = os.path.join(str(tmp_path), "ohlcv_raw")
    feats = os.path.join(str(tmp_path), "features")
    os.makedirs(ohlcv); os.makedirs(feats)

    # Index says ~ -40% (a wrong-but-plausible, non-duplicate series): a smooth
    # ramp from 1000 down to ~600 over the lookback window.
    n = 70
    _write_index(ohlcv, "CNXMETAL", [1000 - i * 6 for i in range(n)])

    # Constituents say ~ +6%: each climbs ~6% over the same window.
    def _feat(sym, start):
        pd.DataFrame({
            "date": pd.date_range("2026-01-01", periods=n, freq="D"),
            "close": [start * (1 + 0.06 * i / (n - 1)) for i in range(n)],
        }).to_parquet(os.path.join(feats, f"{sym}_features.parquet"), index=False)
    for sym, st in [("TATASTEEL", 150), ("JSWSTEEL", 900), ("HINDALCO", 600)]:
        _feat(sym, st)

    monkeypatch.setattr(ss, "load_stocks_config", lambda: {"output_dir": str(tmp_path)})
    monkeypatch.setattr(ss, "load_sector_taxonomy", lambda: {"mapping": {
        "TATASTEEL": {"sector": "Materials"},
        "JSWSTEEL": {"sector": "Materials"},
        "HINDALCO": {"sector": "Materials"},
    }})
    monkeypatch.setattr(ss, "list_symbols_in_sector",
                        lambda s: ["TATASTEEL", "JSWSTEEL", "HINDALCO"])
    ss._contam_cache.clear()

    snap = ss.get_rotation_snapshot()
    mat = next(r for r in snap if r["sector"] == "Materials")
    # The -40% index disagrees with the +6% constituents (>30pp) → constituents win.
    assert mat["data_source"] == "equal_weight_constituents"
    assert mat["return_3m_pct"] > 0   # the real (constituent) direction, not the wrong index


def test_rotation_trusts_index_that_agrees_with_constituents(tmp_path, monkeypatch):
    import os
    ohlcv = os.path.join(str(tmp_path), "ohlcv_raw")
    feats = os.path.join(str(tmp_path), "features")
    os.makedirs(ohlcv); os.makedirs(feats)

    n = 70
    # Index ~ +6% and constituents ~ +6% — they agree, so the (precise) index wins.
    _write_index(ohlcv, "CNXMETAL", [1000 * (1 + 0.06 * i / (n - 1)) for i in range(n)])

    def _feat(sym, start):
        pd.DataFrame({
            "date": pd.date_range("2026-01-01", periods=n, freq="D"),
            "close": [start * (1 + 0.06 * i / (n - 1)) for i in range(n)],
        }).to_parquet(os.path.join(feats, f"{sym}_features.parquet"), index=False)
    for sym, st in [("TATASTEEL", 150), ("JSWSTEEL", 900), ("HINDALCO", 600)]:
        _feat(sym, st)

    monkeypatch.setattr(ss, "load_stocks_config", lambda: {"output_dir": str(tmp_path)})
    monkeypatch.setattr(ss, "load_sector_taxonomy", lambda: {"mapping": {
        "TATASTEEL": {"sector": "Materials"},
        "JSWSTEEL": {"sector": "Materials"},
        "HINDALCO": {"sector": "Materials"},
    }})
    monkeypatch.setattr(ss, "list_symbols_in_sector",
                        lambda s: ["TATASTEEL", "JSWSTEEL", "HINDALCO"])
    ss._contam_cache.clear()

    snap = ss.get_rotation_snapshot()
    mat = next(r for r in snap if r["sector"] == "Materials")
    assert mat["data_source"] == "sector_index"   # agreement → trust the real index
