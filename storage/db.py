import logging
import os
import sqlite3
from pathlib import Path
import datetime
import numpy as np

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "stoxy.db"


def get_conn():
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3
            conn = sqlcipher3.connect(str(DB_PATH))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(DB_PATH))
    except ImportError:
        logger.warning(
            "SQLCIPHER_KEY is set but sqlcipher3 is not installed — "
            "opening unencrypted. Install sqlcipher3 before production."
        )
        conn = sqlite3.connect(str(DB_PATH))

    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


def _sanitize_params(params):
    """
    Convert unsupported types (numpy, datetime, etc.)
    into SQLite-friendly types.
    """
    if not params:
        return params

    sanitized = []

    for p in params:
        # Convert numpy scalars
        if isinstance(p, np.generic):
            sanitized.append(p.item())

        # Convert datetime / pandas Timestamp
        elif isinstance(p, (datetime.datetime, datetime.date)):
            sanitized.append(p.isoformat())

        else:
            sanitized.append(p)

    return tuple(sanitized)


def execute(query, params=()):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(query, _sanitize_params(params))
    conn.commit()
    conn.close()


def fetchall(query, params=()):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(query, _sanitize_params(params))
    rows = cur.fetchall()
    conn.close()
    return rows


def fetchone(query, params=()):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(query, _sanitize_params(params))
    row = cur.fetchone()
    conn.close()
    return row
