-- P2.2: Tax lot ledger
CREATE TABLE IF NOT EXISTS user_tax_lots (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    symbol          TEXT NOT NULL,
    lot_open_ts     TEXT NOT NULL,
    lot_close_ts    TEXT,                -- NULL = still open
    buy_qty         INTEGER NOT NULL,
    remaining_qty   INTEGER NOT NULL,    -- decremented as lots are closed
    cost_basis_per_share REAL NOT NULL,  -- after grandfathering / corp-action adjustment
    original_cost   REAL NOT NULL,       -- raw buy price
    sell_price      REAL,                -- set on close
    realized_pnl    REAL,               -- sell proceeds − cost_basis
    holding_days    INTEGER,
    ltcg_eligible   INTEGER NOT NULL DEFAULT 0,  -- 1 if held >= 365 days
    stcg            INTEGER NOT NULL DEFAULT 0,  -- 1 if STCG applies at close
    fy              TEXT,                -- "2024-25" etc
    corp_action_flag INTEGER NOT NULL DEFAULT 0,  -- 1 if basis was adjusted
    basis_note      TEXT,               -- free-text note on adjustments
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_tax_lots_user_symbol
    ON user_tax_lots(user_id, symbol, lot_open_ts);

CREATE INDEX IF NOT EXISTS idx_tax_lots_user_fy
    ON user_tax_lots(user_id, fy, lot_close_ts);
