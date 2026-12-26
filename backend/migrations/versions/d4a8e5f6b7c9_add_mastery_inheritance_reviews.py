"""add immutable teacher mastery inheritance review acknowledgements

Revision ID: d4a8e5f6b7c9
Revises: c3f9a4d6e7b8
Create Date: 2026-08-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4a8e5f6b7c9"
down_revision: str | None = "c3f9a4d6e7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mastery_inheritance_reviews",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("review_key", sa.String(length=64), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("source_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("target_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("source_knowledge_point_source_id", sa.String(length=64), nullable=True),
        sa.Column("target_knowledge_point_source_id", sa.String(length=64), nullable=False),
        sa.Column("reason_code", sa.String(length=80), nullable=False),
        sa.Column("rule_version", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status = 'acknowledged'",
            name="ck_mastery_inheritance_reviews_status",
        ),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["target_content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("review_key", name="uq_mastery_inheritance_reviews_key"),
    )
    op.create_index(
        "ix_mastery_inheritance_reviews_review_key",
        "mastery_inheritance_reviews",
        ["review_key"],
    )
    op.create_index(
        "ix_mastery_inheritance_reviews_source_content_version_id",
        "mastery_inheritance_reviews",
        ["source_content_version_id"],
    )
    op.create_index(
        "ix_mastery_inheritance_reviews_target_content_version_id",
        "mastery_inheritance_reviews",
        ["target_content_version_id"],
    )
    op.create_index(
        "ix_mastery_inheritance_reviews_reviewed_by_user_id",
        "mastery_inheritance_reviews",
        ["reviewed_by_user_id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    table = sa.table("mastery_inheritance_reviews", sa.column("id", sa.String(length=36)))
    record_count = connection.execute(
        sa.select(sa.func.count()).select_from(table)
    ).scalar_one()
    if record_count:
        raise RuntimeError(
            "mastery-inheritance review acknowledgements exist; refusing destructive downgrade"
        )
    op.drop_index(
        "ix_mastery_inheritance_reviews_reviewed_by_user_id",
        table_name="mastery_inheritance_reviews",
    )
    op.drop_index(
        "ix_mastery_inheritance_reviews_target_content_version_id",
        table_name="mastery_inheritance_reviews",
    )
    op.drop_index(
        "ix_mastery_inheritance_reviews_source_content_version_id",
        table_name="mastery_inheritance_reviews",
    )
    op.drop_index(
        "ix_mastery_inheritance_reviews_review_key",
        table_name="mastery_inheritance_reviews",
    )
    op.drop_table("mastery_inheritance_reviews")
