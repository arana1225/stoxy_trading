-- P0.3: broker accounts table
-- Envelope-encrypted token vault per user × broker.
-- Applied by storage/migrations/runner.py (idempotent).

CREATE TABLE IF NOT EXISTS user_broker_accounts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id             TEXT    NOT NULL,
    broker              TEXT    NOT NULL CHECK (broker IN ('zerodha', 'upstox', 'groww', 'dhan')),
    broker_user_id      TEXT    NOT NULL,
    access_token_enc    BLOB    NOT NULL,
    wrapped_dek         BLOB    NOT NULL,
    public_token_enc    BLOB,
    token_expires_at    TEXT    NOT NULL,
    status              TEXT    NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'expired', 'revoked')),
    scopes              TEXT,
    connected_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    last_synced_at      TEXT,
    UNIQUE (user_id, broker)
);

CREATE INDEX IF NOT EXISTS idx_uba_user_id
    ON user_broker_accounts (user_id);

CREATE INDEX IF NOT EXISTS idx_uba_status
    ON user_broker_accounts (user_id, status);
