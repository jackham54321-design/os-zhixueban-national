"""allow only one open deletion request per user

Revision ID: e2f73c98a451
Revises: d1e4b6097c32
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2f73c98a451"
down_revision: str | None = "d1e4b6097c32"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    duplicate_open_requests = op.get_bind().scalar(
        sa.text(
            """
            SELECT count(*)
            FROM (
                SELECT user_id
                FROM data_deletion_requests
                WHERE status IN ('pending', 'in_progress')
                GROUP BY user_id
                HAVING count(*) > 1
            ) duplicates
            """
        )
    )
    if duplicate_open_requests:
        raise RuntimeError(
            "duplicate open deletion requests must be reconciled before migration"
        )
    op.create_index(
        "uq_data_deletion_requests_open_user",
        "data_deletion_requests",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'in_progress')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_data_deletion_requests_open_user",
        table_name="data_deletion_requests",
    )

