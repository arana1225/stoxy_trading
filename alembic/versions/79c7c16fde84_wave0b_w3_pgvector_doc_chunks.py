"""Wave 0B.W3 — enable pgvector extension and create doc_chunks table with HNSW index.

Revision ID: 79c7c16fde84
Revises: 3e27c290e433
Create Date: 2026-06-05

Postgres only. The `embedding` column is vector(768) with an HNSW cosine
index for fast top-k nearest-neighbour retrieval. On SQLite this migration
is a no-op (the table is managed by create_all without the vector column
on that backend).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

# revision identifiers
revision: str = "79c7c16fde84"
down_revision: Union[str, Sequence[str], None] = "3e27c290e433"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    """Create pgvector extension + doc_chunks table with HNSW index."""
    if not _is_postgres():
        return  # SQLite: create_all handles the table without vector type

    bind = op.get_bind()

    # 1. Enable pgvector extension (idempotent)
    bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))

    # 2. Create the table only if it doesn't exist yet
    if "doc_chunks" in inspect(bind).get_table_names():
        return

    op.create_table(
        "doc_chunks",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("doc_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("ticker", sa.String(32), nullable=True),
        sa.Column("doc_type", sa.String(16), nullable=False),
        sa.Column("source_id", sa.String(64), nullable=False),
        sa.Column("source_url", sa.Text, nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("NOW()")),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("title", sa.Text, nullable=True),
        sa.Column("chunk_text", sa.Text, nullable=False),
        sa.Column("event_type", sa.String(32), nullable=True),
        sa.Column("safety_class", sa.String(16), nullable=True),
        sa.Column("sectors", sa.Text, nullable=True),
        sa.Column("metadata", sa.Text, nullable=True),
        sa.Column("embedding", sa.Text, nullable=True),  # placeholder; ALTER below
    )

    # 3. Replace the placeholder Text column with the real vector type
    bind.execute(sa.text(
        "ALTER TABLE doc_chunks ALTER COLUMN embedding TYPE vector(768) USING NULL"
    ))

    # 4. btree indexes for filtered look-ups
    op.create_index("ix_doc_chunks_doc_id", "doc_chunks", ["doc_id"])
    op.create_index("ix_doc_chunks_ticker", "doc_chunks", ["ticker"])
    op.create_index("ix_doc_chunks_doc_type", "doc_chunks", ["doc_type"])
    op.create_index("ix_doc_chunks_published_at", "doc_chunks", ["published_at"])

    # 5. HNSW index for cosine similarity (pgvector >= 0.5)
    bind.execute(sa.text(
        "CREATE INDEX ix_doc_chunks_embedding_hnsw "
        "ON doc_chunks USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    ))


def downgrade() -> None:
    """Drop doc_chunks table (leave vector extension in place)."""
    if not _is_postgres():
        return

    bind = op.get_bind()
    if "doc_chunks" in inspect(bind).get_table_names():
        bind.execute(sa.text("DROP INDEX IF EXISTS ix_doc_chunks_embedding_hnsw"))
        op.drop_table("doc_chunks")
    # leave the vector extension — other tables may use it
