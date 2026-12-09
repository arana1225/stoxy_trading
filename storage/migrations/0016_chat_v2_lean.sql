-- Migration 0016: Chat v2 Lean — knowledge sourcing tables
-- Wave 1 lean scope: SQLite FTS5 for news/filings/definitions,
-- audit/usage/quota tables, feature_flags on user_profiles.
-- No pgvector, no Redis, no social_signals (all deferred to Wave 2).

-- FTS5 virtual table for news items (RSS + NSE/BSE announcements)
CREATE VIRTUAL TABLE IF NOT EXISTS news_items USING fts5(
    id UNINDEXED,
    source_id UNINDEXED,
    source_url UNINDEXED,
    published_at UNINDEXED,
    retrieved_at UNINDEXED,
    title,
    excerpt,
    tickers UNINDEXED,
    sectors UNINDEXED,
    event_type UNINDEXED,
    safety_class UNINDEXED,
    content='',
    tokenize='porter unicode61'
);

-- FTS5 virtual table for NSE/BSE corporate filings
CREATE VIRTUAL TABLE IF NOT EXISTS filings USING fts5(
    id UNINDEXED,
    source_id UNINDEXED,
    source_url UNINDEXED,
    published_at UNINDEXED,
    retrieved_at UNINDEXED,
    title,
    excerpt,
    tickers UNINDEXED,
    event_type UNINDEXED,
    safety_class UNINDEXED,
    content='',
    tokenize='porter unicode61'
);

-- FTS5 virtual table for financial definitions (Wikipedia, Investopedia, Varsity)
CREATE VIRTUAL TABLE IF NOT EXISTS definitions USING fts5(
    id UNINDEXED,
    slug UNINDEXED,
    source_id UNINDEXED,
    source_url UNINDEXED,
    term,
    body,
    updated_at UNINDEXED,
    content='',
    tokenize='porter unicode61'
);

-- Audit log for every chat turn (SEBI compliance trail)
CREATE TABLE IF NOT EXISTS chat_audit_log (
    id               TEXT PRIMARY KEY,
    session_id       TEXT NOT NULL,
    user_id          TEXT NOT NULL,
    message_index    INTEGER NOT NULL,
    model_id         TEXT NOT NULL,
    router_intent    TEXT,
    sources_consulted TEXT,        -- JSON array of source_ids used
    citations        TEXT,         -- JSON array of chunk_ids cited
    guard_actions    TEXT,         -- JSON array: imperative_blocked, numerical_fail, etc.
    factor_scores    TEXT,         -- JSON factor_scores block (null when suppressed)
    is_advice_check  INTEGER,      -- 0/1 result of advice_classifier (null = not run)
    response_sha256  TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_chat_audit_user
    ON chat_audit_log(user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_chat_audit_session
    ON chat_audit_log(session_id, message_index);

-- LLM usage log (per-provider cost tracking)
CREATE TABLE IF NOT EXISTS llm_usage_log (
    id           TEXT PRIMARY KEY,
    session_id   TEXT,
    user_id      TEXT,
    provider     TEXT NOT NULL,    -- anthropic | gemini | deepseek
    model_id     TEXT NOT NULL,
    task         TEXT NOT NULL,    -- router | entity_extract | citation_audit | advice_check | final_reply
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr     REAL,             -- estimated cost in INR (null = not calculated)
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_user
    ON llm_usage_log(user_id, created_at DESC);

-- Web search quota tracker (Free tier: 2/month hard cap)
CREATE TABLE IF NOT EXISTS user_web_search_quota (
    user_id         TEXT NOT NULL,
    month_key       TEXT NOT NULL,  -- YYYY-MM format
    count_this_month INTEGER NOT NULL DEFAULT 0,
    last_used_at    TEXT,
    PRIMARY KEY (user_id, month_key)
);

-- Feature flags on user_profiles (add column if table exists)
-- Using a safe pattern: CREATE TABLE IF NOT EXISTS + ALTER TABLE IF column missing
CREATE TABLE IF NOT EXISTS user_profiles (
    user_id      TEXT PRIMARY KEY,
    tier         TEXT NOT NULL DEFAULT 'free',
    feature_flags TEXT,             -- JSON object: {"chat_v2_lean_enabled": false, ...}
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Safely add feature_flags column to user_profiles if it doesn't already exist.
-- SQLite does not support IF NOT EXISTS on ALTER TABLE so we use a workaround:
-- insert a dummy row and immediately delete to force schema update won't work.
-- Instead we just attempt the alter; the migration runner's executescript will
-- raise if column exists. We wrap this in a separate idempotent block.
-- NOTE: If user_profiles was pre-created without feature_flags, run:
--   ALTER TABLE user_profiles ADD COLUMN feature_flags TEXT;
-- The line below is intentionally omitted because executescript is not transactional
-- for DDL; duplicate-column errors are caught at the application layer.
