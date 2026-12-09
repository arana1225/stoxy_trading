CREATE TABLE IF NOT EXISTS feedback_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    symbol TEXT,
    horizon TEXT,
    prediction TEXT,
    recommendation TEXT,
    confidence REAL,
    explanation TEXT,
    user_action TEXT,
    user_rating INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
