"""add one-time release consumption and single-published guard

Revision ID: 7f2a9c4e1b6d
Revises: 6c7d2a91e4f0
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7f2a9c4e1b6d"
down_revision: str | None = "6c7d2a91e4f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "release_consumptions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("release_id", sa.String(length=120), nullable=False),
        sa.Column(
            "authorization_file_sha256",
            sa.String(length=64),
            nullable=False,
        ),
        sa.Column("content_version_id", sa.String(length=36), nullable=False),
        sa.Column("approved_by", sa.String(length=120), nullable=False),
        sa.Column("publisher_id", sa.String(length=36), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["content_version_id"],
            ["content_versions.id"],
            name=op.f(
                "fk_release_consumptions_content_version_id_content_versions"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["publisher_id"],
            ["users.id"],
            name=op.f("fk_release_consumptions_publisher_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_release_consumptions")),
        sa.UniqueConstraint(
            "authorization_file_sha256",
            name=op.f(
                "uq_release_consumptions_authorization_file_sha256"
            ),
        ),
        sa.UniqueConstraint(
            "release_id",
            name=op.f("uq_release_consumptions_release_id"),
        ),
    )
    op.create_index(
        op.f("ix_release_consumptions_content_version_id"),
        "release_consumptions",
        ["content_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_release_consumptions_publisher_id"),
        "release_consumptions",
        ["publisher_id"],
        unique=False,
    )
    op.create_index(
        "uq_content_versions_single_published",
        "content_versions",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
        sqlite_where=sa.text("status = 'published'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_content_versions_single_published",
        table_name="content_versions",
    )
    op.drop_index(
        op.f("ix_release_consumptions_publisher_id"),
        table_name="release_consumptions",
    )
    op.drop_index(
        op.f("ix_release_consumptions_content_version_id"),
        table_name="release_consumptions",
    )
    op.drop_table("release_consumptions")
