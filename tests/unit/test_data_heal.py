# tests/unit/test_data_heal.py
import pandas as pd
import stocks.data_validation.heal as H
from stocks.data_validation.integrity_checks import Anomaly

def _anom(sym="KOTAKBANK"):
    return [Anomaly(sym, "unbacked_discontinuity", "2025-07-20", "critical", "x", "refetch")]

def _cfg(tmp_path):
    # sandbox output_dir to a tmp tree so heal never touches the real stocks/outputs
    return {"data_quality": {}, "output_dir": str(tmp_path)}

def test_heal_swaps_when_refetch_clean(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "_refetch_ohlcv", lambda s, a, c: True)
    monkeypatch.setattr(H, "_refetch_corp_actions", lambda s, c: True)
    monkeypatch.setattr(H, "_rebuild_features", lambda s, c: True)
    # re-scan returns clean
    monkeypatch.setattr(H, "_rescan", lambda s, a, c: [])
    res = H.heal_symbol("KOTAKBANK", _anom(), asset_class="stock", cfg=_cfg(tmp_path))
    assert res.action == "healed" and res.after == []

def test_heal_quarantines_when_still_dirty(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "_refetch_ohlcv", lambda s, a, c: True)
    monkeypatch.setattr(H, "_refetch_corp_actions", lambda s, c: True)
    monkeypatch.setattr(H, "_rebuild_features", lambda s, c: True)
    monkeypatch.setattr(H, "_rescan", lambda s, a, c: _anom())  # still dirty
    res = H.heal_symbol("KOTAKBANK", _anom(), asset_class="stock", cfg=_cfg(tmp_path))
    assert res.action == "quarantined"

def test_heal_failed_when_refetch_raises(tmp_path, monkeypatch):
    def boom(*a, **k): raise RuntimeError("no zerodha token")
    monkeypatch.setattr(H, "_refetch_ohlcv", boom)
    res = H.heal_symbol("KOTAKBANK", _anom(), asset_class="stock", cfg=_cfg(tmp_path))
    assert res.action == "failed" and "no zerodha token" in res.detail

def test_heal_failed_when_refetch_returns_false(tmp_path, monkeypatch):
    # a soft fetch failure (returns False, no exception) must route to "failed", not proceed
    monkeypatch.setattr(H, "_refetch_ohlcv", lambda s, a, c: False)
    monkeypatch.setattr(H, "_refetch_corp_actions", lambda s, c: True)
    monkeypatch.setattr(H, "_rebuild_features", lambda s, c: True)
    monkeypatch.setattr(H, "_rescan", lambda s, a, c: [])
    res = H.heal_symbol("KOTAKBANK", _anom(), asset_class="stock", cfg=_cfg(tmp_path))
    assert res.action == "failed" and "reported failure" in res.detail

def test_heal_index_routes_without_corp_actions(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(H, "_refetch_ohlcv", lambda s, a, c: seen.setdefault("ac", a) or True)
    def _corp_should_not_run(s, c):
        raise AssertionError("corp-actions must not be fetched for an index")
    monkeypatch.setattr(H, "_refetch_corp_actions", _corp_should_not_run)
    monkeypatch.setattr(H, "_rebuild_features", lambda s, c: True)
    monkeypatch.setattr(H, "_rescan", lambda s, a, c: [])
    res = H.heal_symbol("CNXMEDIA", _anom("CNXMEDIA"), asset_class="index", cfg=_cfg(tmp_path))
    assert res.action == "healed" and seen["ac"] == "index"

def test_heal_actually_restores_original_on_dirty(tmp_path, monkeypatch):
    # cardinal invariant: a corrupt re-fetch must NOT survive — original bytes restored
    ohlcv = tmp_path / "ohlcv_raw"; ohlcv.mkdir(parents=True)
    live = ohlcv / "KOTAKBANK_ohlcv.parquet"
    live.write_bytes(b"ORIGINAL")
    def _corrupt_refetch(s, a, c):
        live.write_bytes(b"CORRUPT")  # simulate re-fetch overwriting the live file
        return True
    monkeypatch.setattr(H, "_refetch_ohlcv", _corrupt_refetch)
    monkeypatch.setattr(H, "_refetch_corp_actions", lambda s, c: True)
    monkeypatch.setattr(H, "_rebuild_features", lambda s, c: True)
    monkeypatch.setattr(H, "_rescan", lambda s, a, c: _anom())  # still dirty
    res = H.heal_symbol("KOTAKBANK", _anom(), asset_class="stock", cfg=_cfg(tmp_path))
    assert res.action == "quarantined"
    assert live.read_bytes() == b"ORIGINAL"  # restored from backup

def test_heal_defaults_cfg_when_none(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "load_stocks_config", lambda: _cfg(tmp_path))
    monkeypatch.setattr(H, "_refetch_ohlcv", lambda s, a, c: True)
    monkeypatch.setattr(H, "_refetch_corp_actions", lambda s, c: True)
    monkeypatch.setattr(H, "_rebuild_features", lambda s, c: True)
    monkeypatch.setattr(H, "_rescan", lambda s, a, c: [])
    res = H.heal_symbol("KOTAKBANK", _anom(), asset_class="stock", cfg=None)
    assert res.action == "healed"
