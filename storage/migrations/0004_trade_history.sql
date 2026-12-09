-- P1.2 — Console Import
-- user_trade_history: append-only log from Console XLSX/CSV, API accumulation, and Postback.
-- import_jobs: tracks async multipart upload jobs.

CREATE TABLE IF NOT EXISTS user_trade_history (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id            TEXT    NOT NULL,
    broker_account_id  INTEGER REFERENCES user_broker_accounts(id) ON DELETE SET NULL,
    broker_trade_id    TEXT,
    broker_order_id    TEXT,
    symbol             TEXT    NOT NULL,
    exchange           TEXT    NOT NULL DEFAULT 'NSE',
    side               TEXT    NOT NULL CHECK(side IN ('buy', 'sell')),
    quantity           REAL    NOT NULL,
    price              REAL    NOT NULL,
    trade_ts           TEXT    NOT NULL,
    brokerage          REAL    NOT NULL DEFAULT 0,
    stt                REAL    NOT NULL DEFAULT 0,
    stamp_duty         REAL    NOT NULL DEFAULT 0,
    gst                REAL    NOT NULL DEFAULT 0,
    other_charges      REAL    NOT NULL DEFAULT 0,
    source             TEXT    NOT NULL CHECK(source IN ('console_import', 'api_accumulation', 'postback')),
    created_at         TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Dedup: same user + same broker trade ID is one trade.
-- Partial index (WHERE NOT NULL / NOT '') avoids false conflicts on missing IDs.
CREATE UNIQUE INDEX IF NOT EXISTS idx_uth_dedup
    ON user_trade_history (user_id, broker_trade_id)
    WHERE broker_trade_id IS NOT NULL AND broker_trade_id != '';

CREATE INDEX IF NOT EXISTS idx_uth_user_symbol_ts
    ON user_trade_history (user_id, symbol, trade_ts);

CREATE INDEX IF NOT EXISTS idx_uth_user_ts
    ON user_trade_history (user_id, trade_ts);

-- Async import job tracker
CREATE TABLE IF NOT EXISTS import_jobs (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending'
                       CHECK(status IN ('pending', 'running', 'done', 'failed')),
    rows_imported  INTEGER NOT NULL DEFAULT 0,
    errors         TEXT    NOT NULL DEFAULT '[]',
    created_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_import_jobs_user
    ON import_jobs (user_id, created_at);
