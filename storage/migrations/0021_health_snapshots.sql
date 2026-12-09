-- V5 — daily portfolio health-score snapshots (one row per user per day).
-- Captured opportunistically when the overview loads; powers the health-score
-- sparkline + "since last week" delta. Idempotent per (user_id, day).

CREATE TABLE IF NOT EXISTS portfolio_health_snapshots (
    user_id     TEXT    NOT NULL,
    day         TEXT    NOT NULL,   -- 'YYYY-MM-DD'
    score       INTEGER NOT NULL,   -- 0-100 transparent health score
    computed_at TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, day)
);

CREATE INDEX IF NOT EXISTS idx_health_snapshots_user
    ON portfolio_health_snapshots(user_id, day DESC);
