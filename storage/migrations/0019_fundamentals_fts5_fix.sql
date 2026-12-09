-- Migration 0019: Fix fundamentals FTS5 table — drop contentless version and recreate
-- with content stored inline so SELECT queries can return symbol/body columns.
-- The content='' in 0017 created a contentless index where column values are lost.
-- After this migration, run: python -m scripts.ingest_fundamentals
-- (any previously ingested rows are lost and must be re-ingested)

-- Drop contentless table (all indexed data is lost, ingest script repopulates)
DROP TABLE IF EXISTS fundamentals;

-- Recreate as a standard FTS5 table (content stored inline)
CREATE VIRTUAL TABLE IF NOT EXISTS fundamentals USING fts5(
    id           UNINDEXED,
    symbol       UNINDEXED,
    as_of_date   UNINDEXED,
    title,
    body,
    source_id    UNINDEXED,
    safety_class UNINDEXED,
    tokenize='porter unicode61'
);
