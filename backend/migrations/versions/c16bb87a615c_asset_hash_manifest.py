"""store multi-file asset hash manifests

Revision ID: c16bb87a615c
Revises: 8b9578db2f0e
Create Date: 2026-07-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c16bb87a615c"
down_revision: str | None = "8b9578db2f0e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("content_assets") as batch:
        batch.alter_column(
            "sha256",
            new_column_name="hash_manifest",
            existing_type=sa.String(length=64),
            type_=sa.Text(),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("content_assets") as batch:
        batch.alter_column(
            "hash_manifest",
            new_column_name="sha256",
            existing_type=sa.Text(),
            type_=sa.String(length=64),
            existing_nullable=False,
        )

