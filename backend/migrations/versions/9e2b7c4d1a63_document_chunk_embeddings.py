"""add pgvector embeddings to subject document chunks

Revision ID: 9e2b7c4d1a63
Revises: 3c4e7a91b2d8
Create Date: 2026-12-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision: str = "9e2b7c4d1a63"
down_revision: Union[str, Sequence[str], None] = "3c4e7a91b2d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMBEDDING_DIMENSIONS = 768


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Supabase ships pgvector; this only enables it for the database.
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("subject_document_chunks")
    }
    if "embedding" not in columns:
        op.add_column(
            "subject_document_chunks",
            sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=True),
        )
    # No approximate (HNSW/IVFFlat) index on purpose: every search is filtered
    # to one student's subject, which the subject_id index narrows to a few
    # hundred rows. An exact scan over those is fast, and an approximate index
    # combined with that filter can silently return fewer matches than asked.


def downgrade() -> None:
    columns = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("subject_document_chunks")
    }
    if "embedding" in columns:
        op.drop_column("subject_document_chunks", "embedding")
