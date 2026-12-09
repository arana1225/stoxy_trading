"""Sector-feature freshness gate — ML must never train on stale/contaminated
sector features (2026-06-19).

Context: the per-symbol feature parquets carry sector-relative columns
(`sector_index_close`, `excess_return_vs_sector_*`, `sector_momentum_3m`) derived
from the NIFTY sectoral-index parquets. When those indices were contaminated
(yfinance served duplicate historical data), the sector columns silently went
wrong. ML predictions are off today, but a future retrain would learn from the
corrupted features — a latent data-quality trap.

Gate (`ensure_sector_features_fresh`), called first in `batch_train_xgb`:
  1. HARD-STOP if the sector index parquets are contaminated (never build/train
     on duplicate series) — fail loud with a re-fetch instruction.
  2. Rebuild sector features when forced or when stale (feature `sector_index_close`
     disagrees with the index parquet), then verify the rebuild took.
"""
from __future__ import annotations

import os
from unittest.mock import MagicMock

import pandas as pd
import pytest

import stocks.features.build_sector_features as bsf


def _write_index(ohlcv_dir, key, dates, closes):
    pd.DataFrame({"Date": pd.to_datetime(dates), "close": [float(c) for c in closes]}) \
        .to_parquet(os.path.join(ohlcv_dir, f"{key}_ohlcv.parquet"), index=False)


def _write_feature(features_dir, sym, dates, sector_index_close):
    pd.DataFrame({
        "date": pd.to_datetime(dates),
        "close": [100.0] * len(dates),
        "sector_index_close": [float(c) for c in sector_index_close],
    }).to_parquet(os.path.join(features_dir, f"{sym}_features.parquet"), index=False)


def _dirs(tmp_path):
    base = str(tmp_path)
    ohlcv = os.path.join(base, "ohlcv_raw")
    feats = os.path.join(base, "features")
    os.makedirs(ohlcv); os.makedirs(feats)
    return base, ohlcv, feats


_TAXO = {
    "sector_indices": {"Materials": {"yf_symbol": "^CNXMETAL"}},
    "mapping": {"TATASTEEL": {"sector": "Materials"}, "JSWSTEEL": {"sector": "Materials"}},
}


# --- staleness detection -----------------------------------------------------

def test_stale_when_feature_index_close_mismatches_index(tmp_path, monkeypatch):
    base, ohlcv, feats = _dirs(tmp_path)
    dates = pd.date_range("2026-06-10", periods=3, freq="D")
    _write_index(ohlcv, "CNXMETAL", dates, [12000, 12500, 13010])    # real
    _write_feature(feats, "TATASTEEL", dates, [26000, 26500, 26977]) # contaminated (auto)
    monkeypatch.setattr(bsf, "load_sector_taxonomy", lambda: _TAXO)

    stale, reason = bsf._sector_features_stale({"output_dir": base})
    assert stale is True
    assert "TATASTEEL" in reason or "Materials" in reason


def test_fresh_when_feature_index_close_matches_index(tmp_path, monkeypatch):
    base, ohlcv, feats = _dirs(tmp_path)
    dates = pd.date_range("2026-06-10", periods=3, freq="D")
    _write_index(ohlcv, "CNXMETAL", dates, [12000, 12500, 13010])
    _write_feature(feats, "TATASTEEL", dates, [12000, 12500, 13010])  # matches
    monkeypatch.setattr(bsf, "load_sector_taxonomy", lambda: _TAXO)

    stale, _reason = bsf._sector_features_stale({"output_dir": base})
    assert stale is False


def test_stale_when_sector_column_missing(tmp_path, monkeypatch):
    base, ohlcv, feats = _dirs(tmp_path)
    dates = pd.date_range("2026-06-10", periods=3, freq="D")
    _write_index(ohlcv, "CNXMETAL", dates, [12000, 12500, 13010])
    # Feature file with NO sector_index_close column → never built → stale.
    pd.DataFrame({"date": dates, "close": [1, 2, 3]}) \
        .to_parquet(os.path.join(feats, "TATASTEEL_features.parquet"), index=False)
    monkeypatch.setattr(bsf, "load_sector_taxonomy", lambda: _TAXO)

    stale, _reason = bsf._sector_features_stale({"output_dir": base})
    assert stale is True


# --- the gate ----------------------------------------------------------------

def test_gate_hard_stops_on_contaminated_indices(tmp_path, monkeypatch):
    base, ohlcv, _feats = _dirs(tmp_path)
    import stocks.data_ingestion.fetch_sector_indices as fsi
    monkeypatch.setattr(fsi, "list_sector_index_symbols", lambda *a, **k: {"Materials": "^CNXMETAL"})
    monkeypatch.setattr(fsi, "_detect_contaminated_index_files",
                        lambda *a, **k: [("CNXMETAL", "CNXAUTO", 1.0)])
    # build must NOT be reached when contamination is detected.
    build = MagicMock()
    monkeypatch.setattr(bsf, "build_sector_features", build)

    with pytest.raises(bsf.SectorFeatureIntegrityError):
        bsf.ensure_sector_features_fresh({"output_dir": base}, force=True)
    build.assert_not_called()


def test_gate_rebuilds_when_forced(tmp_path, monkeypatch):
    base, ohlcv, _feats = _dirs(tmp_path)
    import stocks.data_ingestion.fetch_sector_indices as fsi
    monkeypatch.setattr(fsi, "list_sector_index_symbols", lambda *a, **k: {})
    monkeypatch.setattr(fsi, "_detect_contaminated_index_files", lambda *a, **k: [])
    build = MagicMock(return_value={"ok": 5})
    monkeypatch.setattr(bsf, "build_sector_features", build)
    monkeypatch.setattr(bsf, "_sector_features_stale", lambda cfg: (False, "fresh"))  # verify passes

    out = bsf.ensure_sector_features_fresh({"output_dir": base}, force=True)
    build.assert_called_once()
    assert out["rebuilt"] is True


def test_gate_skips_rebuild_when_fresh(tmp_path, monkeypatch):
    base, ohlcv, _feats = _dirs(tmp_path)
    import stocks.data_ingestion.fetch_sector_indices as fsi
    monkeypatch.setattr(fsi, "list_sector_index_symbols", lambda *a, **k: {})
    monkeypatch.setattr(fsi, "_detect_contaminated_index_files", lambda *a, **k: [])
    build = MagicMock()
    monkeypatch.setattr(bsf, "build_sector_features", build)
    monkeypatch.setattr(bsf, "_sector_features_stale", lambda cfg: (False, "fresh"))

    out = bsf.ensure_sector_features_fresh({"output_dir": base}, force=False)
    build.assert_not_called()
    assert out["rebuilt"] is False


def test_gate_raises_if_still_stale_after_rebuild(tmp_path, monkeypatch):
    base, ohlcv, _feats = _dirs(tmp_path)
    import stocks.data_ingestion.fetch_sector_indices as fsi
    monkeypatch.setattr(fsi, "list_sector_index_symbols", lambda *a, **k: {})
    monkeypatch.setattr(fsi, "_detect_contaminated_index_files", lambda *a, **k: [])
    monkeypatch.setattr(bsf, "build_sector_features", MagicMock(return_value={"ok": 0}))
    monkeypatch.setattr(bsf, "_sector_features_stale", lambda cfg: (True, "still wrong"))

    with pytest.raises(bsf.SectorFeatureIntegrityError):
        bsf.ensure_sector_features_fresh({"output_dir": base}, force=True)


# --- the gate runs FIRST in training (bypass-proof) --------------------------

def test_batch_train_invokes_gate_first(monkeypatch):
    """The freshness gate must run before any training work, so a gate failure
    aborts training rather than producing a model on stale features."""
    import stocks.models.train_xgboost_model as tx

    class _Sentinel(Exception):
        pass

    def _boom(*a, **k):
        raise _Sentinel()

    # batch_train_xgb imports the gate from its source module at call time.
    monkeypatch.setattr(bsf, "ensure_sector_features_fresh", _boom)
    with pytest.raises(_Sentinel):
        tx.batch_train_xgb()
