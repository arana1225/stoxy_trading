-- Migration 0017: Add fundamentals FTS5 table for chat citations
-- Stores daily fundamental snapshots (P/E, revenue, ROE, etc.) as
-- searchable text chunks. One row per (symbol, as_of_date).
CREATE VIRTUAL TABLE IF NOT EXISTS fundamentals USING fts5(
    id           UNINDEXED,
    symbol       UNINDEXED,
    as_of_date   UNINDEXED,
    title,
    body,
    source_id    UNINDEXED,
    safety_class UNINDEXED,
    content='',
    tokenize='porter unicode61'
);
