"""expand question answer status

Revision ID: 8b9578db2f0e
Revises: 040724aca068
Create Date: 2026-07-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8b9578db2f0e"
down_revision: str | None = "040724aca068"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("questions") as batch:
        batch.alter_column(
            "answer_status",
            existing_type=sa.String(length=40),
            type_=sa.String(length=255),
            existing_nullable=True,
        )


def downgrade() -> None:
    with op.batch_alter_table("questions") as batch:
        batch.alter_column(
            "answer_status",
            existing_type=sa.String(length=255),
            type_=sa.String(length=40),
            existing_nullable=True,
        )

