"""Add transactional review-QA intended-delta usage counters.

Revision ID: b6d8e2f4a901
Revises: a5c7e9f1b3d4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b6d8e2f4a901"
down_revision: str | None = "a5c7e9f1b3d4"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    with op.batch_alter_table("content_review_qa_authorizations") as batch_op:
        batch_op.add_column(
            sa.Column(
                "usage_counters",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("content_review_qa_authorizations") as batch_op:
        batch_op.drop_column("usage_counters")
