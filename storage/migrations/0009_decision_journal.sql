-- P1.10 — Decision Journal
-- First writer: the Decision Coach (buy-side).
-- P1.11 builds the journal service, scorecard, and journal UI on top of this table.
-- Outcome columns (realized_pnl, outcome_pct) are filled later by the P1.11 evaluator job.

CREATE TABLE IF NOT EXISTS decision_journal (
    id                    TEXT PRIMARY KEY,
    user_id               TEXT NOT NULL,
    decision_type         TEXT NOT NULL CHECK(decision_type IN ('buy', 'sell', 'hold')),
    symbol                TEXT NOT NULL,
    quantity              REAL,
    intended_price        REAL,
    stated_reason         TEXT,
    reason_tags           TEXT,          -- JSON array of tag strings, e.g. '["Fundamental thesis","Momentum"]'
    context_snapshot      TEXT,          -- JSON: {entry_score, sizing, behavioral} snapshot at decision time
    capture_source        TEXT NOT NULL DEFAULT 'coach'
                              CHECK(capture_source IN ('coach', 'chat', 'postback')),
    examined_with_stoxy   INTEGER NOT NULL DEFAULT 1,  -- SQLite boolean (1=true, 0=false)
    assistant_session_id  TEXT REFERENCES assistant_sessions(id),
    created_at            TEXT NOT NULL,
    realized_pnl          REAL,
    outcome_pct           REAL,
    outcome_evaluated_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_decision_journal_user_created
    ON decision_journal(user_id, created_at);

CREATE INDEX IF NOT EXISTS idx_decision_journal_user_examined
    ON decision_journal(user_id, examined_with_stoxy);
