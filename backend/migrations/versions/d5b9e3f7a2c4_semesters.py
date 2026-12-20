"""add semesters and link courses to them

Revision ID: d5b9e3f7a2c4
Revises: c4a8f2e6d1b3
Create Date: 2026-12-20 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d5b9e3f7a2c4"
down_revision: Union[str, Sequence[str], None] = "c4a8f2e6d1b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "semesters",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column(
            "is_completed",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_semesters_id", "semesters", ["id"])
    op.create_index("ix_semesters_user_id", "semesters", ["user_id"])

    # Existing courses keep a null semester; students assign one in My Courses.
    with op.batch_alter_table("subjects") as batch:
        batch.add_column(sa.Column("semester_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_subjects_semester_id",
            "semesters",
            ["semester_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_subjects_semester_id", ["semester_id"])


def downgrade() -> None:
    with op.batch_alter_table("subjects") as batch:
        batch.drop_index("ix_subjects_semester_id")
        batch.drop_constraint("fk_subjects_semester_id", type_="foreignkey")
        batch.drop_column("semester_id")
    op.drop_table("semesters")
