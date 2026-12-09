from __future__ import annotations

import datetime as dt
import os
import uuid as _uuid
from typing import Optional, Dict, Any, List
from sqlalchemy import Column, Integer, String, Float, DateTime, Text, Boolean, JSON, Uuid
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from services.db.session import Base, DATABASE_URL

_IS_POSTGRES = DATABASE_URL.startswith("postgresql")

# pgvector type — only meaningful on Postgres; gracefully absent on SQLite.
# D=1024: Matryoshka truncation of gemini-embedding-001 (full D=3072).
# text-embedding-004 (D=768) is unavailable on v1beta. 1024 is the sweet spot:
# well below pgvector HNSW's 2000-dim limit, richer than 768, low memory cost.
_EMBEDDING_DIM = 1024
try:
    from pgvector.sqlalchemy import Vector as _Vector
    _VECTOR_TYPE = _Vector(_EMBEDDING_DIM)
except ImportError:
    _VECTOR_TYPE = Text  # fallback: store as text (not queryable, but won't crash)

_utcnow = lambda: dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)  # noqa: E731


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, index=True)
    symbol = Column(String, index=True, nullable=False)
    target_price = Column(Float, nullable=False)


class FeedbackEvent(Base):
    __tablename__ = "feedback_events"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True)
    symbol: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True)
    horizon_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    rec: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    predicted_price: Mapped[Optional[float]
                            ] = mapped_column(Float, nullable=True)
    current_price: Mapped[Optional[float]
                          ] = mapped_column(Float, nullable=True)

    action_taken: Mapped[Optional[str]] = mapped_column(
        String(16), nullable=True)
    action_size: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    was_helpful: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    user_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    meta: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=_utcnow, nullable=False, index=True
    )


class AssistantSession(Base):
    __tablename__ = "assistant_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="chat")
    # User-supplied conversation title (rename). NULL ⇒ UI falls back to the
    # first-user-message preview, like Claude/ChatGPT before you rename a chat.
    title: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    messages: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    tool_calls: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    decision_journal_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class ChatAuditLog(Base):
    __tablename__ = "chat_audit_log"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    message_index: Mapped[int] = mapped_column(Integer, nullable=False)
    model_id: Mapped[str] = mapped_column(String(64), nullable=False)
    router_intent: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    sources_consulted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    citations: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    guard_actions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    factor_scores: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_advice_check: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    response_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow, nullable=False, index=True)


class LlmUsageLog(Base):
    __tablename__ = "llm_usage_log"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task: Mapped[str] = mapped_column(String(32), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_inr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow, nullable=False, index=True)


class UserProfile(Base):
    __tablename__ = "user_profiles"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tier: Mapped[str] = mapped_column(String(16), nullable=False, default="free")
    feature_flags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class UserWebSearchQuota(Base):
    __tablename__ = "user_web_search_quota"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    month_key: Mapped[str] = mapped_column(String(7), primary_key=True)  # YYYY-MM
    count_this_month: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)


class UserTrade(Base):
    __tablename__ = "user_trades"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)

    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)

    origin: Mapped[str] = mapped_column(
        String(16), default="SIGNAL")  # SIGNAL or PICK
    confidence_score: Mapped[Optional[float]
                             ] = mapped_column(Float, nullable=True)

    status: Mapped[str] = mapped_column(String(16), default="OPEN")
    exit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    exit_reason: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=_utcnow, nullable=False, index=True
    )


# ---------------------------------------------------------------------------
# Phase 1 — Signal store
# ---------------------------------------------------------------------------

class SignalScore(Base):
    """Precomputed per-(symbol, as_of, dimension, horizon) signal score with provenance.

    Hybrid schema (CLAUDE.md §Chat v2 Phase-0 data contracts, v1.7):
      core dimensions    : momentum, valuation, quality, sentiment, insider, options
      technical dims     : trend, volatility, liquidity, coverage  (from factor_scores.py)
      horizons           : 1d, 5d, 21d, 63d

    The compliance gate treats any row with missing source_feature/source_url or a stale
    computed_at as ungrounded and will not surface that dimension.

    as_of is stored as String(10) "YYYY-MM-DD" on both SQLite and Postgres for
    portability. Use dt.date.isoformat() to write and dt.date.fromisoformat() to read.
    """
    __tablename__ = "signal_scores"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    as_of: Mapped[str] = mapped_column(String(10), primary_key=True)      # "YYYY-MM-DD"
    dimension: Mapped[str] = mapped_column(String(32), primary_key=True)
    horizon: Mapped[str] = mapped_column(String(4), primary_key=True)     # "1d"|"5d"|"21d"|"63d"
    dimension_class: Mapped[str] = mapped_column(String(16), nullable=False)  # 'core' | 'technical'
    score: Mapped[int] = mapped_column(Integer, nullable=False)               # 0–10 neutral
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True) # 0.0–1.0; null = not computed
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source_feature: Mapped[str] = mapped_column(String(128), nullable=False)
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)    # canonical NSE/BSE URL or whitelisted source
    computed_method: Mapped[str] = mapped_column(String(64), nullable=False)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)


# ---------------------------------------------------------------------------
# Wave 0B.W3 — pgvector doc store
# ---------------------------------------------------------------------------

class DocChunk(Base):
    """One text chunk from a news article, filing, or definition.

    On Postgres the `embedding` column holds a pgvector vector(768) and
    supports HNSW cosine-similarity queries. On SQLite the column falls
    back to Text (store-only, no vector queries) so the app stays runnable
    in dev without pgvector. The Alembic migration activates the real type
    only on Postgres.
    """
    __tablename__ = "doc_chunks"

    id: Mapped[_uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=_uuid.uuid4
    )
    doc_id: Mapped[_uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    ticker: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    doc_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    published_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True, index=True)
    retrieved_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    event_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    safety_class: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    # sectors and metadata stored as JSON text (works on both SQLite and Postgres)
    sectors: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_: Mapped[Optional[str]] = mapped_column("metadata", Text, nullable=True)
    # embedding: vector(1024) on Postgres, Text on SQLite
    embedding = Column(_VECTOR_TYPE, nullable=True)
    # object_storage_path: Supabase Storage key for the raw source document (W5)
    object_storage_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


# ---------------------------------------------------------------------------
# Phase 1 — Coverage tier store (§3.11 / §7.1)
# ---------------------------------------------------------------------------

class SymbolCoverage(Base):
    """Per-symbol coverage tier assignment — updated by the signal ingestion pipeline.

    Tier values (§3.11):
      signal-grade — complete 5-dim core signals AND recent docs (filing + news within 90d)
      doc-grade    — has recent docs but core signals are incomplete (<5 dims)
      thin         — neither condition met; chat degrades gracefully per §3.10

    The compliance gate reads this tier at serve time to decide which signal
    dimensions it may surface.  A missing row is treated the same as 'thin'.
    """
    __tablename__ = "symbol_coverage"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    tier: Mapped[str] = mapped_column(String(16), nullable=False)   # "signal-grade"|"doc-grade"|"thin"
    signal_dims_present: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    has_recent_filing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_recent_news: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evaluated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)
