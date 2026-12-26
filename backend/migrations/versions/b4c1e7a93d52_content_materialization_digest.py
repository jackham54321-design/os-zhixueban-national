"""add content materialization digest

Revision ID: b4c1e7a93d52
Revises: 9b3d6e8f2a10
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4c1e7a93d52"
down_revision: str | None = "9b3d6e8f2a10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "content_versions",
        sa.Column(
            "materialization_sha256",
            sa.String(length=64),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("content_versions", "materialization_sha256")
