-- 0006_behavioral.sql
-- Behavioral pattern classifier results (P1.5).
-- One row per classify() call; re-computed when the user triggers a Mirror refresh.
-- patterns is a JSON array: [{name, score, confidence, evidence_count}]

CREATE TABLE IF NOT EXISTS behavioral_model (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id            TEXT    NOT NULL,
    archetype          TEXT    NOT NULL,
    patterns           TEXT    NOT NULL,       -- JSON: [{name, score, confidence, evidence_count}]
    trade_count_basis  INTEGER NOT NULL,
    model_version      TEXT    NOT NULL DEFAULT 'v1',
    computed_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_behavioral_model_user_ts
    ON behavioral_model (user_id, computed_at);
