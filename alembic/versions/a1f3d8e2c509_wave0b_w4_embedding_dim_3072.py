"""Wave 0B.W4 — alter doc_chunks.embedding from vector(768) to vector(1024).

text-embedding-004 (D=768) is unavailable on the v1beta API endpoint.
gemini-embedding-001 (native D=3072) with Matryoshka truncation to D=1024 is
used instead. 1024 is below pgvector HNSW's 2000-dim hard limit, richer than
768, and low-memory compared to full 3072.

Revision ID: a1f3d8e2c509
Revises: 79c7c16fde84
Create Date: 2026-06-05
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text

revision: str = "a1f3d8e2c509"
down_revision: Union[str, Sequence[str], None] = "79c7c16fde84"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return

    bind = op.get_bind()

    # Guard: table may not exist if W3 migration was skipped
    if "doc_chunks" not in inspect(bind).get_table_names():
        return

    # Drop HNSW index before ALTER (Postgres requires this for type change)
    bind.execute(text("DROP INDEX IF EXISTS ix_doc_chunks_embedding_hnsw"))

    # Resize the embedding column; USING NULL sets existing rows to NULL
    bind.execute(text(
        "ALTER TABLE doc_chunks "
        "ALTER COLUMN embedding TYPE vector(1024) USING NULL"
    ))

    # Rebuild HNSW cosine index for the new dimension (1024 < 2000 HNSW limit)
    bind.execute(text(
        "CREATE INDEX ix_doc_chunks_embedding_hnsw "
        "ON doc_chunks USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    ))


def downgrade() -> None:
    if not _is_postgres():
        return

    bind = op.get_bind()
    if "doc_chunks" not in inspect(bind).get_table_names():
        return

    bind.execute(text("DROP INDEX IF EXISTS ix_doc_chunks_embedding_hnsw"))

    bind.execute(text(
        "ALTER TABLE doc_chunks "
        "ALTER COLUMN embedding TYPE vector(768) USING NULL"
    ))
    # Note: downgrade back to 768 also requires the HNSW rebuild

    bind.execute(text(
        "CREATE INDEX ix_doc_chunks_embedding_hnsw "
        "ON doc_chunks USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    ))
