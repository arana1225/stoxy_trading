-- Migration 0012: Daily Briefs table (P2.4)
-- Holdings-aware personalized morning brief generated at 08:30 IST daily.

CREATE TABLE IF NOT EXISTS daily_briefs (
    id            TEXT PRIMARY KEY,           -- UUID
    user_id       TEXT NOT NULL,
    brief_date    TEXT NOT NULL,              -- YYYY-MM-DD (IST date)
    market_context   TEXT,                   -- JSON: {regime, nifty_change_pct, adv_dec_ratio, vix}
    holdings_events  TEXT,                   -- JSON: [{symbol, event_type, detail}]
    probability_deltas TEXT,                 -- JSON: [{symbol, horizon, direction, confidence}] — READY cells only
    action_items     TEXT,                   -- JSON: [string] — Socratic prompts only, no imperatives
    narrative        TEXT,                   -- Full LLM-generated brief text (output_guard applied)
    teaser           TEXT,                   -- 1-line teaser for free tier
    tier_required    TEXT NOT NULL DEFAULT 'pro', -- 'free' | 'pro' | 'pro_plus'
    generated_at     TEXT NOT NULL,          -- ISO-8601 UTC
    tool_calls_log   TEXT,                   -- JSON: [{tool, input, output_summary}] for audit
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_daily_briefs_user_date
    ON daily_briefs (user_id, brief_date DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_briefs_user_date_unique
    ON daily_briefs (user_id, brief_date);
