-- Stoxy Watchlist & Alerts Schema
-- Run: sqlite3 storage/stoxy.db < storage/migrations/watchlist_alerts.sql

-- User watchlist: symbols a user wants to track
CREATE TABLE IF NOT EXISTS user_watchlist (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       TEXT    NOT NULL,
    symbol        TEXT    NOT NULL,
    added_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    notes         TEXT,
    UNIQUE(user_id, symbol)
);

CREATE INDEX IF NOT EXISTS idx_watchlist_user ON user_watchlist(user_id);
CREATE INDEX IF NOT EXISTS idx_watchlist_symbol ON user_watchlist(symbol);

-- Alert rules: per-user per-symbol triggers
CREATE TABLE IF NOT EXISTS alert_rule (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       TEXT    NOT NULL,
    symbol        TEXT    NOT NULL,
    alert_type    TEXT    NOT NULL,   -- price_spike|volume_spike|sentiment_shift|regime_change|earnings_near
    threshold     REAL,               -- type-specific numeric threshold (e.g., 3.0 for 3% move)
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_alert_rule_user ON alert_rule(user_id, symbol);

-- Alert history: fired alerts log
CREATE TABLE IF NOT EXISTS alert_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       TEXT    NOT NULL,
    symbol        TEXT    NOT NULL,
    alert_type    TEXT    NOT NULL,
    message       TEXT    NOT NULL,
    value         REAL,               -- actual value that triggered (e.g., 4.2 for 4.2% move)
    fired_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    acknowledged  INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_alert_history_user ON alert_history(user_id, fired_at DESC);
CREATE INDEX IF NOT EXISTS idx_alert_history_symbol ON alert_history(symbol, fired_at DESC);
