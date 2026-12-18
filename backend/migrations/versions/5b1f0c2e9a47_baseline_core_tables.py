"""baseline: create the core tables

The core tables used to be created only by Base.metadata.create_all() at
startup, so `alembic upgrade head` failed on an empty database. This revision
creates them in their original shape; the later revisions then evolve them.

It is idempotent: on databases where the tables already exist (created by the
old create_all), each table is skipped, so upgrading those databases is safe.

Revision ID: 5b1f0c2e9a47
Revises:
Create Date: 2026-12-18 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "5b1f0c2e9a47"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if "users" not in _existing_tables():
        # Original shape: is_verified and google_sub_id are added, and
        # hashed_password made nullable, by later revisions.
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("full_name", sa.String(length=80), nullable=False),
            sa.Column("email", sa.String(length=254), nullable=False),
            sa.Column("hashed_password", sa.String(length=255), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_users_id", "users", ["id"], unique=False)
        op.create_index("ix_users_email", "users", ["email"], unique=True)

    if "deadlines" not in _existing_tables():
        op.create_table(
            "deadlines",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("title", sa.String(length=150), nullable=False),
            sa.Column("course", sa.String(length=100), nullable=True),
            sa.Column("due_date", sa.Date(), nullable=False),
            sa.Column("kind", sa.String(length=20), nullable=False),
            sa.Column("priority", sa.String(length=20), nullable=False),
            sa.Column("completed", sa.Boolean(), nullable=False),
            sa.Column("grade", sa.Float(), nullable=True),
            sa.Column("owner_id", sa.Integer(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_deadlines_id", "deadlines", ["id"], unique=False)
        op.create_index(
            "ix_deadlines_owner_id", "deadlines", ["owner_id"], unique=False
        )

    if "subjects" not in _existing_tables():
        # Original shape: code and description are added by 3c4e7a91b2d8.
        op.create_table(
            "subjects",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("expected_quiz_count", sa.Integer(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.CheckConstraint(
                "expected_quiz_count >= 0",
                name="ck_subjects_quiz_count_nonnegative",
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_subjects_id", "subjects", ["id"], unique=False)
        op.create_index("ix_subjects_user_id", "subjects", ["user_id"], unique=False)

    if "subject_assessments" not in _existing_tables():
        op.create_table(
            "subject_assessments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("assessment_type", sa.String(length=20), nullable=False),
            sa.Column("title", sa.String(length=120), nullable=False),
            sa.Column("max_marks", sa.Float(), nullable=False),
            sa.Column("obtained_marks", sa.Float(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.CheckConstraint(
                "max_marks > 0",
                name="ck_assessments_max_marks_positive",
            ),
            sa.CheckConstraint(
                "obtained_marks IS NULL OR "
                "(obtained_marks >= 0 AND obtained_marks <= max_marks)",
                name="ck_assessments_obtained_marks_valid",
            ),
            sa.CheckConstraint(
                "assessment_type IN ('quiz', 'midterm', 'final')",
                name="ck_assessments_type_valid",
            ),
            sa.ForeignKeyConstraint(
                ["subject_id"], ["subjects.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_subject_assessments_id", "subject_assessments", ["id"], unique=False
        )
        op.create_index(
            "ix_subject_assessments_subject_id",
            "subject_assessments",
            ["subject_id"],
            unique=False,
        )


def downgrade() -> None:
    op.drop_table("subject_assessments")
    op.drop_table("subjects")
    op.drop_table("deadlines")
    op.drop_table("users")
