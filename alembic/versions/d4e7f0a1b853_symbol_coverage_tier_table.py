"""Phase 1 §3.11/§7.1 — symbol_coverage tier table.

Stores per-symbol coverage tier (signal-grade / doc-grade / thin) computed
by the signal ingestion pipeline.  The compliance gate reads this at serve
time to decide which dimensions it may surface.

A missing row is treated as 'thin' by the serve-time reader — recreating
the table from scratch on downgrade is safe because the pipeline refills it.

Revision ID: d4e7f0a1b853
Revises: c3f1a2b8d946
Create Date: 2026-06-06
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d4e7f0a1b853"
down_revision: Union[str, Sequence[str], None] = "c3f1a2b8d946"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use raw SQL so we can guard with IF NOT EXISTS — safe for both dialects.
    op.execute("""
        CREATE TABLE IF NOT EXISTS symbol_coverage (
            symbol              VARCHAR(32) NOT NULL PRIMARY KEY,
            tier                VARCHAR(16) NOT NULL,
            signal_dims_present INTEGER     NOT NULL DEFAULT 0,
            has_recent_filing   BOOLEAN     NOT NULL DEFAULT 0,
            has_recent_news     BOOLEAN     NOT NULL DEFAULT 0,
            evaluated_at        TIMESTAMP   NOT NULL
        )
    """)


def downgrade() -> None:
    op.drop_table("symbol_coverage")
