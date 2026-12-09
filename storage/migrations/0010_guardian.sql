-- P2.1: Real-Time Guardian events table
CREATE TABLE IF NOT EXISTS guardian_events (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    trigger_order_id TEXT,
    rule_name   TEXT NOT NULL,
    severity    TEXT NOT NULL DEFAULT 'warning',  -- 'warning' | 'critical'
    intervention_message TEXT,
    trade_payload TEXT,   -- JSON snapshot of the triggering trade
    acknowledged INTEGER NOT NULL DEFAULT 0,
    push_sent   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_guardian_events_user
    ON guardian_events(user_id, created_at DESC);

-- Guardian sensitivity settings per user
CREATE TABLE IF NOT EXISTS guardian_settings (
    user_id              TEXT PRIMARY KEY,
    revenge_trade_window_minutes INTEGER NOT NULL DEFAULT 120,
    oversize_threshold_pct       REAL NOT NULL DEFAULT 30.0,
    concentration_threshold_pct  REAL NOT NULL DEFAULT 40.0,
    enabled              INTEGER NOT NULL DEFAULT 1,
    updated_at           TEXT NOT NULL DEFAULT (datetime('now'))
);
