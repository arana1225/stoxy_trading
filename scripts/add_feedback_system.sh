#!/usr/bin/env bash
set -euo pipefail

# Run from repo root
root="$(pwd)"

# Create folders if missing
mkdir -p "$root/api/routers" "$root/schemas" "$root/storage" "stocks/outputs"

# ---------- api/routers/feedback.py ----------
cat > "$root/api/routers/feedback.py" <<'PY'
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import List, Optional
from datetime import datetime

from schemas.feedback import FeedbackIn, FeedbackOut
from storage.feedback_store import get_store, FeedbackStore

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackOut)
def create_feedback(
    payload: FeedbackIn,
    store: FeedbackStore = Depends(get_store),
) -> FeedbackOut:
    try:
        fid = store.add_feedback(payload)
        fb = store.get_by_id(fid)
        if not fb:
            raise HTTPException(status_code=500, detail="Failed to persist feedback")
        return fb
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{user_id}", response_model=List[FeedbackOut])
def list_user_feedback(
    user_id: str,
    symbol: Optional[str] = Query(default=None, description="Filter by symbol"),
    limit: int = Query(default=200, ge=1, le=1000),
    store: FeedbackStore = Depends(get_store),
) -> List[FeedbackOut]:
    try:
        return store.get_by_user(user_id=user_id, symbol=symbol, limit=limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/all", response_model=List[FeedbackOut])
def list_all_feedback(
    symbol: Optional[str] = Query(default=None, description="Filter by symbol"),
    since: Optional[datetime] = Query(default=None, description="ISO datetime lower bound"),
    until: Optional[datetime] = Query(default=None, description="ISO datetime upper bound"),
    limit: int = Query(default=500, ge=1, le=2000),
    store: FeedbackStore = Depends(get_store),
) -> List[FeedbackOut]:
    try:
        return store.get_all(symbol=symbol, since=since, until=until, limit=limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
PY

# ---------- schemas/feedback.py ----------
cat > "$root/schemas/feedback.py" <<'PY'
from pydantic import BaseModel, Field, validator
from typing import Optional, Dict, Any, Literal
from datetime import datetime

ActionLiteral = Literal["view", "followed", "ignored", "overrode"]
DecisionLiteral = Literal["buy", "sell", "hold", "no_trade"]


class FeedbackIn(BaseModel):
    user_id: str = Field(..., description="App user id")
    symbol: str = Field(..., description="Ticker symbol, e.g. TCS")
    action: ActionLiteral = Field(..., description="What the user did with the signal")
    decision: DecisionLiteral = Field(..., description="User's decision")
    model_decision: DecisionLiteral = Field(..., description="Model's suggested decision")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Model confidence 0-1")
    price_at_decision: float = Field(..., gt=0, description="Market price when user decided")
    horizon_days: int = Field(..., gt=0, description="Target horizon in trading days")
    notes: Optional[str] = Field(None, description="Optional free text")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Arbitrary extra context")

    @validator("symbol")
    def upper_symbol(cls, v: str) -> str:
        return v.strip().upper()


class FeedbackOut(FeedbackIn):
    id: int
    created_at: datetime
PY

# ---------- storage/feedback_store.py ----------
cat > "$root/storage/feedback_store.py" <<'PY'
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
            row = cur.fetchall()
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
PY

echo "✅ Feedback System files created."
echo "Next:"
echo "  1) Wire router in your FastAPI app (e.g., api/main.py):"
echo "     from api.routers import feedback"
echo '     app.include_router(feedback.router)'
echo "  2) Commit: git add api/routers/feedback.py schemas/feedback.py storage/feedback_store.py && git commit -m 'Add Feedback System (router/schema/store)'"
