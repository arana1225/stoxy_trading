-- Migration 0013: Portfolio Events table (P2.5)
-- Holdings-scoped event calendar for earnings, corp-actions, insider filings.

CREATE TABLE IF NOT EXISTS portfolio_events (
    id            TEXT PRIMARY KEY,           -- UUID
    user_id       TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    event_type    TEXT NOT NULL,              -- 'earnings' | 'corp_action' | 'insider' | 'dividend' | 'result'
    event_date    TEXT,                       -- YYYY-MM-DD (expected/confirmed)
    event_detail  TEXT,                       -- JSON: event-type-specific payload
    days_away     INTEGER,
    push_sent     INTEGER NOT NULL DEFAULT 0, -- boolean
    push_sent_at  TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_portfolio_events_user
    ON portfolio_events (user_id, event_date ASC);

CREATE INDEX IF NOT EXISTS idx_portfolio_events_symbol
    ON portfolio_events (user_id, symbol, event_date ASC);
