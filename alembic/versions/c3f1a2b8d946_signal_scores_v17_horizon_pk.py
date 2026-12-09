"""signal_scores v1.7 — add horizon to PK, confidence, source_url.

v1.7 promotes horizon to part of the primary key so that the same dimension
(e.g. "momentum") can carry different scores for each prediction horizon
(1d, 5d, 21d, 63d).  Two non-null provenance columns are also added:
  - confidence  REAL   nullable  — 0.0–1.0 model confidence; NULL = not computed
  - source_url  TEXT   nullable  — canonical NSE/BSE or whitelisted outlet URL

On Postgres the table is recreated (DROP + CREATE) because Postgres does not
support modifying primary keys in-place.  Since signal_scores is a computed
cache (re-populated by the Phase 1 ingestion pipeline), data loss on
recreation is acceptable — the next ingestion run refills the table.

On SQLite the two new columns are added via ALTER TABLE; the primary key
cannot be changed in SQLite so the composite-key enforcement is handled at
the application layer (upsert logic) until the table is migrated to Postgres.

Revision ID: c3f1a2b8d946
Revises: b2e4f9c1d730
Create Date: 2026-06-06
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c3f1a2b8d946"
down_revision: Union[str, Sequence[str], None] = "b2e4f9c1d730"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DIALECT = None  # resolved lazily in upgrade/downgrade


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if _is_postgres():
        # Recreate the table with the new PK that includes horizon.
        op.execute("DROP TABLE IF EXISTS signal_scores")
        op.execute("""
            CREATE TABLE signal_scores (
                symbol           VARCHAR(32)  NOT NULL,
                as_of            VARCHAR(10)  NOT NULL,
                dimension        VARCHAR(32)  NOT NULL,
                horizon          VARCHAR(4)   NOT NULL,
                dimension_class  VARCHAR(16)  NOT NULL,
                score            SMALLINT     NOT NULL,
                confidence       REAL,
                label            VARCHAR(64)  NOT NULL,
                description      TEXT         NOT NULL,
                source_feature   VARCHAR(128) NOT NULL,
                source_url       TEXT,
                computed_method  VARCHAR(64)  NOT NULL,
                computed_at      TIMESTAMP    NOT NULL,
                PRIMARY KEY (symbol, as_of, dimension, horizon)
            )
        """)
    else:
        # SQLite: recreate the table with the new 4-column PK via batch_alter_table.
        # signal_scores is a computed cache — data loss on recreation is acceptable;
        # the next ingestion run refills it.
        op.execute("DROP TABLE IF EXISTS signal_scores")
        op.execute("""
            CREATE TABLE signal_scores (
                symbol           VARCHAR(32)  NOT NULL,
                as_of            VARCHAR(10)  NOT NULL,
                dimension        VARCHAR(32)  NOT NULL,
                horizon          VARCHAR(4)   NOT NULL,
                dimension_class  VARCHAR(16)  NOT NULL,
                score            INTEGER      NOT NULL,
                confidence       REAL,
                label            VARCHAR(64)  NOT NULL,
                description      TEXT         NOT NULL,
                source_feature   VARCHAR(128) NOT NULL,
                source_url       TEXT,
                computed_method  VARCHAR(64)  NOT NULL,
                computed_at      TIMESTAMP    NOT NULL,
                PRIMARY KEY (symbol, as_of, dimension, horizon)
            )
        """)


def downgrade() -> None:
    if _is_postgres():
        # Restore the pre-v1.7 schema (no horizon, no confidence, no source_url).
        op.execute("DROP TABLE IF EXISTS signal_scores")
        op.execute("""
            CREATE TABLE signal_scores (
                symbol           VARCHAR(32)  NOT NULL,
                as_of            VARCHAR(10)  NOT NULL,
                dimension        VARCHAR(32)  NOT NULL,
                dimension_class  VARCHAR(16)  NOT NULL,
                score            SMALLINT     NOT NULL,
                label            VARCHAR(64)  NOT NULL,
                description      TEXT         NOT NULL,
                source_feature   VARCHAR(128) NOT NULL,
                computed_method  VARCHAR(64)  NOT NULL,
                computed_at      TIMESTAMP    NOT NULL,
                PRIMARY KEY (symbol, as_of, dimension)
            )
        """)
    else:
        with op.batch_alter_table("signal_scores") as batch_op:
            batch_op.drop_column("horizon")
            batch_op.drop_column("confidence")
            batch_op.drop_column("source_url")
