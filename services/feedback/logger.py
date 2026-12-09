import sqlite3
import os
import json
from typing import Optional

DB_PATH = os.getenv("STOXY_DB", "stoxy.db")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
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
        )
    """)
    return conn


def log_feedback(data: dict):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO feedback_logs
        (user_id, symbol, horizon, prediction, recommendation, confidence,
         explanation, user_action, user_rating)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        data.get("user_id"),
        data.get("symbol"),
        data.get("horizon"),
        json.dumps(data.get("prediction")),
        data.get("recommendation"),
        data.get("confidence"),
        json.dumps(data.get("explanation")),
        data.get("user_action"),
        data.get("user_rating"),
    ))
    conn.commit()
    conn.close()


def fetch_feedback(user_id: str, limit: int = 50):
    """
    Fetch feedback logs for a given user.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, symbol, horizon, prediction, recommendation,
               confidence, explanation, user_action, user_rating, created_at
        FROM feedback_logs
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT ?
    """, (user_id, limit))

    rows = cursor.fetchall()
    conn.close()

    result = []
    for row in rows:
        result.append({
            "id": row[0],
            "symbol": row[1],
            "horizon": row[2],
            "prediction": json.loads(row[3]) if row[3] else None,
            "recommendation": row[4],
            "confidence": row[5],
            "explanation": json.loads(row[6]) if row[6] else None,
            "user_action": row[7],
            "user_rating": row[8],
            "created_at": row[9],
        })
    return result


def fetch_all_feedback(
    limit: int = 100,
    symbol: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None
):
    """
    Fetch feedback logs across all users, optionally filtered by symbol and date range.
    """
    conn = get_db()
    cursor = conn.cursor()

    query = """
        SELECT id, user_id, symbol, horizon, prediction, recommendation,
               confidence, explanation, user_action, user_rating, created_at
        FROM feedback_logs
        WHERE 1=1
    """
    params = []

    if symbol:
        query += " AND symbol = ?"
        params.append(symbol)

    if from_date:
        query += " AND date(created_at) >= date(?)"
        params.append(from_date)

    if to_date:
        query += " AND date(created_at) <= date(?)"
        params.append(to_date)

    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)

    cursor.execute(query, tuple(params))
    rows = cursor.fetchall()
    conn.close()

    result = []
    for row in rows:
        result.append({
            "id": row[0],
            "user_id": row[1],
            "symbol": row[2],
            "horizon": row[3],
            "prediction": json.loads(row[4]) if row[4] else None,
            "recommendation": row[5],
            "confidence": row[6],
            "explanation": json.loads(row[7]) if row[7] else None,
            "user_action": row[8],
            "user_rating": row[9],
            "created_at": row[10],
        })
    return result
