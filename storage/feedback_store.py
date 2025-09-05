import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Optional, List, Any, Dict

from schemas.feedback import FeedbackIn, FeedbackOut

DEFAULT_DB_PATH = os.environ.get("STOXY_DB_PATH", "stocks/outputs/stoxy.db")

DDL = """
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  user_id TEXT NOT NULL,
  symbol TEXT NOT NULL,
  action TEXT NOT NULL,
  decision TEXT NOT NULL,
  model_decision TEXT NOT NULL,
  confidence REAL NOT NULL,
  price_at_decision REAL NOT NULL,
  horizon_days INTEGER NOT NULL,
  notes TEXT,
  metadata_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user_id);
CREATE INDEX IF NOT EXISTS idx_feedback_symbol ON feedback(symbol);
CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedback(created_at);
"""

def _ensure_parent(path: str) -> None:
    d = os.path.dirname(path)
    if d and not os.path.exists(d):
        os.makedirs(d, exist_ok=True)

@contextmanager
def _conn(db_path: str):
    _ensure_parent(db_path)
    con = sqlite3.connect(db_path)
    try:
        con.execute("PRAGMA journal_mode=WAL;")
        con.execute("PRAGMA synchronous=NORMAL;")
        yield con
        con.commit()
    finally:
        con.close()

class FeedbackStore:
    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        self._init()

    def _init(self) -> None:
        with _conn(self.db_path) as con:
            for stmt in filter(None, DDL.split(";")):
                s = stmt.strip()
                if s:
                    con.execute(s)

    # ---------- Write ----------
    def add_feedback(self, payload: FeedbackIn) -> int:
        created_at = datetime.utcnow().isoformat(timespec="seconds")
        metadata_json = self._to_json(payload.metadata)
        with _conn(self.db_path) as con:
            cur = con.execute(
                """
                INSERT INTO feedback (
                  created_at, user_id, symbol, action, decision, model_decision,
                  confidence, price_at_decision, horizon_days, notes, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at,
                    payload.user_id,
                    payload.symbol,
                    payload.action,
                    payload.decision,
                    payload.model_decision,
                    float(payload.confidence),
                    float(payload.price_at_decision),
                    int(payload.horizon_days),
                    payload.notes,
                    metadata_json,
                ),
            )
            return int(cur.lastrowid)

    # ---------- Read ----------
    def get_by_id(self, fid: int) -> Optional[FeedbackOut]:
        with _conn(self.db_path) as con:
            cur = con.execute("SELECT * FROM feedback WHERE id = ?", (fid,))
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def get_by_user(self, user_id: str, symbol: Optional[str] = None, limit: int = 200) -> List[FeedbackOut]:
        q = "SELECT * FROM feedback WHERE user_id = ?"
        args: List[Any] = [user_id]
        if symbol:
            q += " AND symbol = ?"
            args.append(symbol.upper())
        q += " ORDER BY created_at DESC LIMIT ?"
        args.append(int(limit))
        with _conn(self.db_path) as con:
            cur = con.execute(q, tuple(args))
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_all(
        self,
        symbol: Optional[str] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        limit: int = 500,
    ) -> List[FeedbackOut]:
        q = "SELECT * FROM feedback WHERE 1=1"
        args: List[Any] = []
        if symbol:
            q += " AND symbol = ?"
            args.append(symbol.upper())
        if since:
            q += " AND created_at >= ?"
            args.append(since.isoformat(timespec="seconds"))
        if until:
            q += " AND created_at <= ?"
            args.append(until.isoformat(timespec="seconds"))
        q += " ORDER BY created_at DESC LIMIT ?"
        args.append(int(limit))
        with _conn(self.db_path) as con:
            cur = con.execute(q, tuple(args))
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    # ---------- Helpers ----------
    @staticmethod
    def _to_json(obj: Optional[Dict]) -> Optional[str]:
        if obj is None:
            return None
        try:
            import json
            return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
        except Exception:
            return None

    @staticmethod
    def _from_json(txt: Optional[str]) -> Optional[Dict]:
        if not txt:
            return None
        try:
            import json
            return json.loads(txt)
        except Exception:
            return None

    def _row_to_model(self, row: sqlite3.Row) -> FeedbackOut:
        (
            fid,
            created_at,
            user_id,
            symbol,
            action,
            decision,
            model_decision,
            confidence,
            price_at_decision,
            horizon_days,
            notes,
            metadata_json,
        ) = row
        return FeedbackOut(
            id=int(fid),
            created_at=datetime.fromisoformat(created_at),
            user_id=user_id,
            symbol=symbol,
            action=action,             # type: ignore[arg-type]
            decision=decision,         # type: ignore[arg-type]
            model_decision=model_decision,  # type: ignore[arg-type]
            confidence=float(confidence),
            price_at_decision=float(price_at_decision),
            horizon_days=int(horizon_days),
            notes=notes,
            metadata=self._from_json(metadata_json),
        )

# FastAPI dependency
def get_store() -> FeedbackStore:
    return FeedbackStore()
