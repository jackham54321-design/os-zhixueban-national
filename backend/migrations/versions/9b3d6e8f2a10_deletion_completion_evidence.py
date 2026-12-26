"""add deletion completion evidence

Revision ID: 9b3d6e8f2a10
Revises: 7f2a9c4e1b6d
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9b3d6e8f2a10"
down_revision: str | None = "7f2a9c4e1b6d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "data_deletion_requests",
        sa.Column(
            "completion_evidence_ref",
            sa.String(length=500),
            nullable=True,
        ),
    )
    op.add_column(
        "data_deletion_requests",
        sa.Column(
            "completion_evidence_sha256",
            sa.String(length=64),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column(
        "data_deletion_requests",
        "completion_evidence_sha256",
    )
    op.drop_column(
        "data_deletion_requests",
        "completion_evidence_ref",
    )
