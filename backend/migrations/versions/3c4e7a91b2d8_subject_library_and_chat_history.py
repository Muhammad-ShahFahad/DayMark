"""add subject library and persistent AI conversations

Revision ID: 3c4e7a91b2d8
Revises: f68a2d4c190b
Create Date: 2026-12-16 12:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3c4e7a91b2d8"
down_revision: Union[str, Sequence[str], None] = "f68a2d4c190b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "code" not in {column["name"] for column in inspector.get_columns("subjects")}:
        op.add_column("subjects", sa.Column("code", sa.String(length=32)))
    if "description" not in {
        column["name"] for column in inspector.get_columns("subjects")
    }:
        op.add_column("subjects", sa.Column("description", sa.String(length=500)))

    tables = set(inspector.get_table_names())
    if "subject_documents" not in tables:
        op.create_table(
            "subject_documents",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("owner_id", sa.Integer(), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("storage_key", sa.String(length=64), nullable=False),
            sa.Column("file_type", sa.String(length=20), nullable=False),
            sa.Column("content_type", sa.String(length=100), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column(
                "category",
                sa.String(length=40),
                server_default="other_materials",
                nullable=False,
            ),
            sa.Column("folder", sa.String(length=100), nullable=True),
            sa.Column(
                "is_archived",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            ),
            sa.Column(
                "processing_status",
                sa.String(length=20),
                server_default="queued",
                nullable=False,
            ),
            sa.Column("extracted_text", sa.Text(), nullable=True),
            sa.Column(
                "uploaded_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(
                ["owner_id"],
                ["users.id"],
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["subject_id"],
                ["subjects.id"],
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("storage_key"),
        )
        op.create_index(
            "ix_subject_documents_id", "subject_documents", ["id"], unique=False
        )
        op.create_index(
            "ix_subject_documents_subject_id",
            "subject_documents",
            ["subject_id"],
            unique=False,
        )
        op.create_index(
            "ix_subject_documents_owner_id",
            "subject_documents",
            ["owner_id"],
            unique=False,
        )

    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "subject_document_chunks" not in tables:
        op.create_table(
            "subject_document_chunks",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("document_id", sa.Integer(), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("owner_id", sa.Integer(), nullable=False),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(
                ["document_id"],
                ["subject_documents.id"],
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["owner_id"],
                ["users.id"],
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["subject_id"],
                ["subjects.id"],
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "document_id",
                "chunk_index",
                name="uq_subject_document_chunks_document_index",
            ),
        )
        for column in ("id", "document_id", "subject_id", "owner_id"):
            op.create_index(
                f"ix_subject_document_chunks_{column}",
                "subject_document_chunks",
                [column],
                unique=False,
            )

    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "chat_conversations" not in tables:
        op.create_table(
            "chat_conversations",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("student_id", sa.Integer(), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=True),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(
                ["student_id"], ["users.id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["subject_id"], ["subjects.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in ("id", "student_id", "subject_id"):
            op.create_index(
                f"ix_chat_conversations_{column}",
                "chat_conversations",
                [column],
                unique=False,
            )

    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "chat_messages" not in tables:
        op.create_table(
            "chat_messages",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("conversation_id", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("metadata", sa.JSON(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.CheckConstraint(
                "role IN ('user', 'assistant', 'system')",
                name="ck_chat_messages_role_valid",
            ),
            sa.ForeignKeyConstraint(
                ["conversation_id"],
                ["chat_conversations.id"],
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in ("id", "conversation_id"):
            op.create_index(
                f"ix_chat_messages_{column}",
                "chat_messages",
                [column],
                unique=False,
            )

    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "generated_artifacts" not in tables:
        op.create_table(
            "generated_artifacts",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("conversation_id", sa.Integer(), nullable=False),
            sa.Column("student_id", sa.Integer(), nullable=False),
            sa.Column("artifact_type", sa.String(length=40), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("storage_reference", sa.String(length=255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(
                ["conversation_id"],
                ["chat_conversations.id"],
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["student_id"], ["users.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in ("id", "conversation_id", "student_id"):
            op.create_index(
                f"ix_generated_artifacts_{column}",
                "generated_artifacts",
                [column],
                unique=False,
            )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    for table in (
        "generated_artifacts",
        "chat_messages",
        "chat_conversations",
        "subject_document_chunks",
        "subject_documents",
    ):
        if table in tables:
            op.drop_table(table)

    columns = {column["name"] for column in inspector.get_columns("subjects")}
    if "description" in columns:
        op.drop_column("subjects", "description")
    if "code" in columns:
        op.drop_column("subjects", "code")
