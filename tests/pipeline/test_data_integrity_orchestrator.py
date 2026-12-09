# tests/pipeline/test_data_integrity_orchestrator.py
import json
import pandas as pd
import pipelines.data_integrity as DI

def test_run_writes_review_file_and_flags(tmp_path, monkeypatch):
    # one corrupt index symbol, scan returns an anomaly, no apply
    monkeypatch.setattr(DI, "_iter_universe", lambda cfg: [("CNXMEDIA", "index")])
    from stocks.data_validation.integrity_checks import Anomaly
    monkeypatch.setattr(DI, "_scan_one", lambda sym, ac, cfg: [Anomaly(sym, "impossible_move", "2026-05-27", "critical", "x", "refetch")])
    monkeypatch.setattr(DI, "_REVIEW_FILE", tmp_path / "review.json")
    out = DI.run_integrity_check(apply=False, cfg={"data_quality": {}, "output_dir": str(tmp_path)})
    assert out["summary"]["flagged"] == 1 and out["summary"]["healed"] == 0
    assert (tmp_path / "review.json").exists()

def test_run_apply_calls_heal(tmp_path, monkeypatch):
    from stocks.data_validation.integrity_checks import Anomaly
    from stocks.data_validation.heal import HealResult
    monkeypatch.setattr(DI, "_iter_universe", lambda cfg: [("CNXMEDIA", "index")])
    monkeypatch.setattr(DI, "_scan_one", lambda sym, ac, cfg: [Anomaly(sym, "impossible_move", "2026-05-27", "critical", "x", "refetch")])
    monkeypatch.setattr(DI, "_REVIEW_FILE", tmp_path / "review.json")
    called = {}
    def fake_heal(sym, anoms, *, asset_class, cfg):
        called["sym"] = sym
        return HealResult(sym, "healed", anoms, [], "ok")
    monkeypatch.setattr(DI, "heal_symbol", fake_heal)
    out = DI.run_integrity_check(apply=True, cfg={"data_quality": {}, "output_dir": str(tmp_path)})
    assert called["sym"] == "CNXMEDIA" and out["summary"]["healed"] == 1


def test_daily_step_runs_checkonly_by_default(monkeypatch):
    import pipelines.daily_ingestion_pipeline as DP
    captured = {}
    def fake_run(apply, **k):
        captured["apply"] = apply
        return {"summary": {"total": 1, "clean": 1, "flagged": 0, "healed": 0, "quarantined": 0}}
    monkeypatch.setattr(DP, "_integrity_run", fake_run)
    monkeypatch.setattr(DP, "_integrity_auto_heal", lambda: False)
    out = DP.step_data_integrity_check()
    assert out["status"] == "ok" and captured["apply"] is False
