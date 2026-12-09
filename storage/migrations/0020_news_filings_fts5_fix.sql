-- Migration 0020: Fix news_items + filings FTS5 tables — drop the contentless
-- versions from 0016 and recreate with content stored inline, so MATCH queries
-- can return title/excerpt/published_at/source_url. The content='' in 0016 created
-- contentless indexes where every column value is lost on SELECT (NULL), and the
-- `published_at >= since` filter then dropped every row — so news/filings retrieval
-- silently returned nothing (benchmark gaps B06/B07/B01). Same fix already applied
-- to definitions (0018) and fundamentals (0019); news/filings were missed.
-- After this migration, repopulate: python -m services.news_pipeline.daily_poller

-- Drop contentless tables (only stale, unretrievable seed rows are lost).
DROP TABLE IF EXISTS news_items;
DROP TABLE IF EXISTS filings;

-- Recreate as standard FTS5 tables (content stored inline → columns retrievable).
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
    tokenize='porter unicode61'
);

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
    tokenize='porter unicode61'
);
