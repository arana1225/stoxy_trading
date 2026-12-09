"""Wave 0B.W5 — add doc_chunks.object_storage_path column.

Stores the Supabase Storage object key for the raw source document.
NULL means the document was ingested before W5 or with store_raw=False.
Re-ingestion with store_raw=True will populate this column.

Revision ID: b2e4f9c1d730
Revises: a1f3d8e2c509
Create Date: 2026-06-05
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text

revision: str = "b2e4f9c1d730"
down_revision: Union[str, Sequence[str], None] = "a1f3d8e2c509"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(bind) -> bool:
    return "doc_chunks" in inspect(bind).get_table_names()


def _column_exists(bind, column_name: str) -> bool:
    cols = {c["name"] for c in inspect(bind).get_columns("doc_chunks")}
    return column_name in cols


def upgrade() -> None:
    bind = op.get_bind()
    if not _table_exists(bind):
        return
    if _column_exists(bind, "object_storage_path"):
        return  # idempotent — already applied

    with op.batch_alter_table("doc_chunks") as batch_op:
        batch_op.add_column(
            sa.Column("object_storage_path", sa.Text, nullable=True)
        )


def downgrade() -> None:
    bind = op.get_bind()
    if not _table_exists(bind):
        return
    if not _column_exists(bind, "object_storage_path"):
        return

    with op.batch_alter_table("doc_chunks") as batch_op:
        batch_op.drop_column("object_storage_path")
