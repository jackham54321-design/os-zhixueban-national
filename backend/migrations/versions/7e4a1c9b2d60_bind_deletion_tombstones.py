"""bind deletion tombstones to the original participant UUID

Revision ID: 7e4a1c9b2d60
Revises: 04b19d8c2e73
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7e4a1c9b2d60"
down_revision: str | None = "04b19d8c2e73"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    completed = connection.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM data_deletion_requests
            WHERE status = 'completed'
            """
        )
    )
    if completed:
        raise RuntimeError(
            "completed deletion requests require manual original-subject "
            "tombstone reconciliation before this migration"
        )
    op.add_column(
        "data_deletion_requests",
        sa.Column(
            "subject_tombstone_sha256",
            sa.String(length=64),
            nullable=True,
        ),
    )
    connection.execute(
        sa.text(
            """
            UPDATE data_deletion_requests
            SET subject_tombstone_sha256 =
                encode(sha256(convert_to(lower(user_id), 'UTF8')), 'hex')
            """
        )
    )
    op.alter_column(
        "data_deletion_requests",
        "subject_tombstone_sha256",
        nullable=False,
    )
    op.create_index(
        op.f("ix_data_deletion_requests_subject_tombstone_sha256"),
        "data_deletion_requests",
        ["subject_tombstone_sha256"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_data_deletion_requests_subject_tombstone_sha256"),
        table_name="data_deletion_requests",
    )
    op.drop_column(
        "data_deletion_requests",
        "subject_tombstone_sha256",
    )
