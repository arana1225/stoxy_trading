-- Migration 0018: Fix definitions FTS5 table — drop contentless version and recreate
-- with content stored inline so MATCH queries can return term/body columns.
-- The content='' in 0016 created a contentless index where column values are lost.
-- After this migration, run: python -m scripts.seed_definitions

-- Drop contentless table (all indexed data is lost, seed script repopulates)
DROP TABLE IF EXISTS definitions;

-- Recreate as a standard FTS5 table (content stored inline)
CREATE VIRTUAL TABLE IF NOT EXISTS definitions USING fts5(
    id UNINDEXED,
    slug UNINDEXED,
    source_id UNINDEXED,
    source_url UNINDEXED,
    term,
    body,
    updated_at UNINDEXED,
    tokenize='porter unicode61'
);
