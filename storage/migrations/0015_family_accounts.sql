-- 0015_family_accounts.sql
-- Family / multi-account linking with explicit consent.

CREATE TABLE IF NOT EXISTS family_links (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id   TEXT    NOT NULL,   -- user who initiated the link request
    member_user_id  TEXT    NOT NULL,   -- user being linked
    display_name    TEXT    NOT NULL DEFAULT '',  -- friendly name (e.g. "Spouse", "Parent")
    status          TEXT    NOT NULL DEFAULT 'pending',  -- 'pending' | 'accepted' | 'revoked'
    consent_token   TEXT    NOT NULL,   -- short-lived token sent to member for consent
    consented_at    TEXT,               -- ISO timestamp when member accepted
    revoked_at      TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uix_family_link
    ON family_links(owner_user_id, member_user_id);

-- Consolidated snapshot cache (rebuilt on demand)
CREATE TABLE IF NOT EXISTS family_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id   TEXT    NOT NULL,
    snapshot_date   TEXT    NOT NULL,  -- YYYY-MM-DD
    holdings_json   TEXT    NOT NULL,  -- JSON array of consolidated holdings
    risk_json       TEXT    NOT NULL,  -- JSON: concentration, sector_exposure, overlap
    generated_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uix_family_snapshot
    ON family_snapshots(owner_user_id, snapshot_date);
