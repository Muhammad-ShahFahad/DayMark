"""add profiles, friendships, blocks, reports, and document sharing

Revision ID: c4a8f2e6d1b3
Revises: b7d3e5f1a920
Create Date: 2026-12-20 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4a8f2e6d1b3"
down_revision: Union[str, Sequence[str], None] = "b7d3e5f1a920"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _timestamp(name: str = "created_at") -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    )


def _user_fk(name: str) -> sa.Column:
    return sa.Column(
        name,
        sa.Integer(),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("username", sa.String(30), nullable=True))
        batch.add_column(sa.Column("bio", sa.String(300), nullable=True))
        batch.add_column(sa.Column("university", sa.String(120), nullable=True))
        batch.add_column(sa.Column("program", sa.String(120), nullable=True))
        batch.add_column(
            sa.Column(
                "profile_visibility",
                sa.String(20),
                server_default="public",
                nullable=False,
            )
        )
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    with op.batch_alter_table("subject_documents") as batch:
        batch.add_column(
            sa.Column(
                "visibility",
                sa.String(20),
                server_default="private",
                nullable=False,
            )
        )
    op.create_index(
        "ix_subject_documents_visibility", "subject_documents", ["visibility"]
    )

    op.create_table(
        "friendships",
        sa.Column("id", sa.Integer(), primary_key=True),
        _user_fk("user_low_id"),
        _user_fk("user_high_id"),
        _user_fk("requester_id"),
        sa.Column("status", sa.String(20), nullable=False),
        _timestamp(),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_low_id", "user_high_id", name="uq_friendships_pair"),
        sa.CheckConstraint("user_low_id < user_high_id", name="ck_friendships_order"),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted')",
            name="ck_friendships_status_valid",
        ),
    )
    op.create_index("ix_friendships_id", "friendships", ["id"])
    op.create_index("ix_friendships_user_low_id", "friendships", ["user_low_id"])
    op.create_index("ix_friendships_user_high_id", "friendships", ["user_high_id"])

    op.create_table(
        "user_blocks",
        sa.Column("id", sa.Integer(), primary_key=True),
        _user_fk("blocker_id"),
        _user_fk("blocked_id"),
        _timestamp(),
        sa.UniqueConstraint("blocker_id", "blocked_id", name="uq_user_blocks_pair"),
    )
    op.create_index("ix_user_blocks_id", "user_blocks", ["id"])
    op.create_index("ix_user_blocks_blocker_id", "user_blocks", ["blocker_id"])
    op.create_index("ix_user_blocks_blocked_id", "user_blocks", ["blocked_id"])

    op.create_table(
        "reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        _user_fk("reporter_id"),
        sa.Column("target_type", sa.String(20), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(40), nullable=False),
        sa.Column("details", sa.String(1000), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        _timestamp(),
        sa.CheckConstraint(
            "target_type IN ('user', 'document')",
            name="ck_reports_target_type_valid",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'reviewed', 'dismissed')",
            name="ck_reports_status_valid",
        ),
    )
    op.create_index("ix_reports_id", "reports", ["id"])
    op.create_index("ix_reports_reporter_id", "reports", ["reporter_id"])
    op.create_index("ix_reports_target_id", "reports", ["target_id"])

    for table, constraint in (
        ("document_likes", "uq_document_likes_pair"),
        ("saved_documents", "uq_saved_documents_pair"),
    ):
        op.create_table(
            table,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "document_id",
                sa.Integer(),
                sa.ForeignKey("subject_documents.id", ondelete="CASCADE"),
                nullable=False,
            ),
            _user_fk("user_id"),
            _timestamp(),
            sa.UniqueConstraint("document_id", "user_id", name=constraint),
        )
        op.create_index(f"ix_{table}_id", table, ["id"])
        op.create_index(f"ix_{table}_document_id", table, ["document_id"])
        op.create_index(f"ix_{table}_user_id", table, ["user_id"])


def downgrade() -> None:
    for table in ("saved_documents", "document_likes", "reports", "user_blocks", "friendships"):
        op.drop_table(table)

    op.drop_index("ix_subject_documents_visibility", table_name="subject_documents")
    with op.batch_alter_table("subject_documents") as batch:
        batch.drop_column("visibility")

    op.drop_index("ix_users_username", table_name="users")
    with op.batch_alter_table("users") as batch:
        for column in ("profile_visibility", "program", "university", "bio", "username"):
            batch.drop_column(column)
