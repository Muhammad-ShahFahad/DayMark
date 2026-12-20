"""add scheduled_date to subject assessments

Revision ID: b7d3e5f1a920
Revises: 9e2b7c4d1a63
Create Date: 2026-12-20 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7d3e5f1a920"
down_revision: Union[str, Sequence[str], None] = "9e2b7c4d1a63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("subject_assessments")
    }
    if "scheduled_date" not in columns:
        op.add_column(
            "subject_assessments",
            sa.Column("scheduled_date", sa.Date(), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("subject_assessments", "scheduled_date")
