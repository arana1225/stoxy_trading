-- P1.1: user holdings snapshot
-- Applied by storage/migrations/runner.py (idempotent).

CREATE TABLE IF NOT EXISTS user_holdings_snapshot (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id             TEXT    NOT NULL,
    broker_account_id   INTEGER REFERENCES user_broker_accounts(id) ON DELETE CASCADE,
    symbol              TEXT    NOT NULL,
    exchange            TEXT    NOT NULL DEFAULT 'NSE',
    isin                TEXT,
    quantity            REAL    NOT NULL DEFAULT 0,
    avg_price           REAL    NOT NULL DEFAULT 0,
    last_price          REAL    NOT NULL DEFAULT 0,
    pnl                 REAL    NOT NULL DEFAULT 0,
    day_change          REAL    NOT NULL DEFAULT 0,
    snapshot_at         TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_uhs_user_snapshot
    ON user_holdings_snapshot (user_id, snapshot_at);

CREATE INDEX IF NOT EXISTS idx_uhs_user_symbol
    ON user_holdings_snapshot (user_id, symbol);
