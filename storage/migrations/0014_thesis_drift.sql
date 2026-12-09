-- 0014_thesis_drift.sql
-- Stores per-holding fundamental snapshots for thesis-drift detection.

CREATE TABLE IF NOT EXISTS thesis_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT    NOT NULL,
    symbol          TEXT    NOT NULL,
    snapshot_date   TEXT    NOT NULL,  -- YYYY-MM-DD
    snapshot_type   TEXT    NOT NULL,  -- 'purchase' | 'current'
    fundamentals    TEXT    NOT NULL,  -- JSON blob of fund_* values
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uix_thesis_snapshot
    ON thesis_snapshots(user_id, symbol, snapshot_date, snapshot_type);

CREATE TABLE IF NOT EXISTS thesis_drift_alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT    NOT NULL,
    symbol          TEXT    NOT NULL,
    alert_date      TEXT    NOT NULL,  -- YYYY-MM-DD
    drift_metrics   TEXT    NOT NULL,  -- JSON: {metric: {purchase, current, pct_change, flag}}
    drift_score     REAL    NOT NULL,  -- 0.0–1.0 composite severity
    summary         TEXT,              -- LLM-generated Socratic summary
    acknowledged    INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_drift_alerts_user
    ON thesis_drift_alerts(user_id, alert_date);
