-- P0.2 — Storage Hardening
-- Consolidates all tables that previously lived in stray DB files into a
-- single storage/stoxy.db. All statements are idempotent (IF NOT EXISTS).
-- Applied by storage/migrations/runner.py — do not run raw against a
-- production DB without first running scripts/consolidate_dbs.py.

-- ---------------------------------------------------------------------------
-- Core prediction tables (from storage/migrations/create_tables.sql)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS prediction_snapshot (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol                TEXT    NOT NULL,
    prediction_date       DATE    NOT NULL,
    target_date           DATE    NOT NULL,
    horizon_days          INTEGER NOT NULL,
    base_price            REAL    NOT NULL,
    expected_price        REAL    NOT NULL,
    predicted_return_pct  REAL    NOT NULL,
    predicted_direction   TEXT    NOT NULL,
    confidence_pct        REAL    NOT NULL,
    prob_up               REAL    NOT NULL,
    model_name            TEXT    NOT NULL,
    model_version         TEXT    NOT NULL,
    created_at            TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS prediction_evaluation (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id        INTEGER NOT NULL,
    actual_price         REAL    NOT NULL,
    realized_return_pct  REAL    NOT NULL,
    direction_correct    INTEGER NOT NULL,   -- BOOLEAN: 0/1
    abs_error_pct        REAL    NOT NULL,
    evaluated_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS daily_model_metrics (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    date                     DATE    NOT NULL,
    horizon_days             INTEGER NOT NULL,
    total_predictions        INTEGER NOT NULL,
    directional_accuracy     REAL    NOT NULL,
    avg_realized_return      REAL    NOT NULL,
    median_realized_return   REAL    NOT NULL,
    mean_abs_error           REAL    NOT NULL,
    worst_loss               REAL    NOT NULL,
    confidence_accuracy_corr REAL    NOT NULL,
    no_signal_rate           REAL    NOT NULL,
    UNIQUE(date, horizon_days)
);

CREATE TABLE IF NOT EXISTS model_diagnosis (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    date                 DATE    NOT NULL,
    horizon_days         INTEGER NOT NULL,
    issue_type           TEXT    NOT NULL,
    severity             TEXT    NOT NULL,
    recommended_action   TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS live_price_cache (
    symbol     TEXT      PRIMARY KEY,
    price      REAL      NOT NULL,
    source     TEXT      NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ---------------------------------------------------------------------------
-- Feedback (from storage/migrations/feedback.sql + feedback_store.py DDL)
-- Two overlapping table names exist in the legacy code: "feedback" (raw sqlite3
-- via feedback_store.py) and "feedback_events" (SQLAlchemy ORM in models.py).
-- Both are kept; feedback_events is the canonical forward-looking table.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS feedback (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at          TEXT    NOT NULL,
    user_id             TEXT    NOT NULL,
    symbol              TEXT    NOT NULL,
    action              TEXT    NOT NULL,
    decision            TEXT    NOT NULL,
    model_decision      TEXT    NOT NULL,
    confidence          REAL    NOT NULL,
    price_at_decision   REAL    NOT NULL,
    horizon_days        INTEGER NOT NULL,
    notes               TEXT,
    metadata_json       TEXT
);

CREATE INDEX IF NOT EXISTS idx_feedback_user    ON feedback(user_id);
CREATE INDEX IF NOT EXISTS idx_feedback_symbol  ON feedback(symbol);
CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedback(created_at);

CREATE TABLE IF NOT EXISTS feedback_events (
    id                INTEGER  PRIMARY KEY AUTOINCREMENT,
    user_id           TEXT,
    symbol            TEXT,
    model_name        TEXT,
    horizon_days      INTEGER,
    rec               TEXT,
    confidence        REAL,
    predicted_price   REAL,
    current_price     REAL,
    action_taken      TEXT,
    action_size       REAL,
    was_helpful       INTEGER,   -- BOOLEAN: 0/1
    user_note         TEXT,
    meta              TEXT,      -- JSON blob
    created_at        TIMESTAMP  NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_feedback_events_user      ON feedback_events(user_id);
CREATE INDEX IF NOT EXISTS idx_feedback_events_symbol    ON feedback_events(symbol);
CREATE INDEX IF NOT EXISTS idx_feedback_events_created   ON feedback_events(created_at);

-- ---------------------------------------------------------------------------
-- User trades (from services/db/models.py UserTrade)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_trades (
    id               INTEGER  PRIMARY KEY AUTOINCREMENT,
    user_id          TEXT     NOT NULL,
    symbol           TEXT     NOT NULL,
    entry_price      REAL     NOT NULL,
    quantity         INTEGER  NOT NULL,
    origin           TEXT     NOT NULL DEFAULT 'SIGNAL',
    confidence_score REAL,
    status           TEXT     NOT NULL DEFAULT 'OPEN',
    exit_price       REAL,
    exit_reason      TEXT,
    created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_user_trades_user   ON user_trades(user_id);
CREATE INDEX IF NOT EXISTS idx_user_trades_symbol ON user_trades(symbol);

-- ---------------------------------------------------------------------------
-- Watchlist + Alerts (from storage/migrations/watchlist_alerts.sql)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_watchlist (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id   TEXT    NOT NULL,
    symbol    TEXT    NOT NULL,
    added_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    notes     TEXT,
    UNIQUE(user_id, symbol)
);

CREATE INDEX IF NOT EXISTS idx_watchlist_user   ON user_watchlist(user_id);
CREATE INDEX IF NOT EXISTS idx_watchlist_symbol ON user_watchlist(symbol);

CREATE TABLE IF NOT EXISTS alert_rule (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT    NOT NULL,
    symbol     TEXT    NOT NULL,
    alert_type TEXT    NOT NULL,
    threshold  REAL,
    enabled    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_alert_rule_user ON alert_rule(user_id, symbol);

CREATE TABLE IF NOT EXISTS alert_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      TEXT    NOT NULL,
    symbol       TEXT    NOT NULL,
    alert_type   TEXT    NOT NULL,
    message      TEXT    NOT NULL,
    value        REAL,
    fired_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    acknowledged INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_alert_history_user   ON alert_history(user_id, fired_at);
CREATE INDEX IF NOT EXISTS idx_alert_history_symbol ON alert_history(symbol, fired_at);

-- ---------------------------------------------------------------------------
-- Alerts (legacy simple table from models.py Alert)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS alerts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol       TEXT    NOT NULL,
    target_price REAL    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_alerts_symbol ON alerts(symbol);

-- ---------------------------------------------------------------------------
-- Paper orders (referenced in §2.6 as "retained existing tables")
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS paper_orders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT    NOT NULL,
    symbol     TEXT    NOT NULL,
    side       TEXT    NOT NULL,   -- buy|sell
    quantity   REAL    NOT NULL,
    price      REAL    NOT NULL,
    status     TEXT    NOT NULL DEFAULT 'pending',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_paper_orders_user ON paper_orders(user_id);
